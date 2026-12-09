#!/usr/bin/env python3
"""Hourly snapshot of the hiscores (and the TempleOSRS collection log) for every player in players.json.

Storage stays small:
- data/snapshots/<day>-<player>-hiscores.json: one file per player per Dutch calendar day. Every run overwrites
  today's file, but only when the stats changed, so each day ends up holding that day's final state.
- data/recent/<player>.json: change points of the last ~26 hours, only used to work out "the last 24 hours".
- data/times/<player>.json: when levels, kill counts and whole millions of XP changed (hourly checks, last TIMES_DAYS
  days, only what changed), so the timeline can put a level-up or a kill milestone at the time we first saw it.
- data/history.json is only rewritten when something in it changed, so a quiet hour means no commit.
"""
import json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
DATA = ROOT / "data"
SNAP = DATA / "snapshots"
RECENT = DATA / "recent"
TIMES = DATA / "times"
TIMES_DAYS = 60  # the timeline knows the time of hiscores changes for this many days
HEADERS = {"User-Agent": "cape-cc-progress-tracker (clan fan site, 1 request per player per hour)"}
TZ = ZoneInfo("Europe/Amsterdam")  # the clan's day starts at midnight Dutch time
NOW = datetime.now(timezone.utc).replace(microsecond=0)
TODAY = NOW.astimezone(TZ).date().isoformat()
TEMPLE_EVERY_HOURS = 3  # the collection log changes less often; be extra kind to TempleOSRS
SYNC_FILE = DATA / "sync.json"  # when we last asked each source, for the (i) panel on the page

HISCORE_URLS = {
    "main":     "https://secure.runescape.com/m=hiscore_oldschool/index_lite.json?player=",
    "ironman":  "https://secure.runescape.com/m=hiscore_oldschool_ironman/index_lite.json?player=",
    "hardcore": "https://secure.runescape.com/m=hiscore_oldschool_hardcore_ironman/index_lite.json?player=",
    "ultimate": "https://secure.runescape.com/m=hiscore_oldschool_ultimate/index_lite.json?player=",
}
# TempleOSRS collection log (community site). Only has data for players who synced their log
# with the TempleOSRS RuneLite plugin; everyone else gets an error and is skipped.
TEMPLE_CLOG_URL = "https://templeosrs.com/api/collection-log/player_collection_log.php?categories=all&includenames=1&player="
TEMPLE_RECENT_URL = "https://templeosrs.com/api/collection-log/player_recent_items.php?count=200&player="
# The full collection log: every category with its item ids in the in-game order, and every item's name. Used by the page
# to show every slot of a boss (also the ones nobody has yet). Asked at most once a day, kept in data/clog_meta.json.
TEMPLE_CATS_URL = "https://templeosrs.com/api/collection-log/categories.php"
TEMPLE_ITEMS_URL = "https://templeosrs.com/api/collection-log/items.php"
# Drop of the month: drop rates from the OSRS Wiki drop tables, GE prices from the Wiki's price API.
# Both are only asked for items that actually dropped, and remembered in data/drops.json.
WIKI_DROPS_URL = "https://oldschool.runescape.wiki/api.php?action=bucket&format=json&query="
WIKI_PRICES_URL = "https://prices.runescape.wiki/api/v1/osrs/latest"
DROPS_FILE = DATA / "drops.json"
CLUE_TIERS = ("beginner", "easy", "medium", "hard", "elite", "master")
# The Wiki's casket tables give the chance per reward roll, and a casket has several rolls (the same number of
# rolls is equally likely: beginner 1-3, easy 2-4, medium 3-5, hard 4-6, elite 4-6, master 5-7; OSRS Wiki
# "Reward casket (<tier>)" pages). We count a clue drop per casket. The Bloodhound is rolled once per master casket.
CASKET_ROLLS = {"beginner": (1, 3), "easy": (2, 4), "medium": (3, 5), "hard": (4, 6), "elite": (4, 6), "master": (5, 7)}
CASKET_RE = re.compile(r"reward casket \((\w+)\)", re.I)
# Raid chest tables on the Wiki give the chance *given a purple*. For the purples we multiply by an
# assumed personal purple chance per raid (CoX ~30k points, ToB normal 4-man, ToA ~300 invocations).
RAID_PURPLE = {
    "chambers_of_xeric": (29, {"dexterous prayer scroll", "arcane prayer scroll", "twisted buckler",
        "dragon hunter crossbow", "dinh's bulwark", "ancestral hat", "ancestral robe top", "ancestral robe bottom",
        "dragon claws", "elder maul", "kodai insignia", "twisted bow", "olmlet"}),
    "theatre_of_blood": (36, {"avernic defender hilt", "ghrazi rapier", "sanguinesti staff", "justiciar faceguard",
        "justiciar chestguard", "justiciar legguards", "scythe of vitur"}),
    "tombs_of_amascut": (25, {"osmumten's fang", "lightbearer", "elidinis' ward", "masori mask", "masori body",
        "masori chaps", "tumeken's shadow"}),
}
RATE_OVERRIDES = {"tumeken's guardian": (3500, "Tombs of Amascut")}  # the Wiki says "Varies"
RATE_RETRY_DAYS, RATE_GIVE_UP_DAYS = 3, 30  # a drop rate the Wiki did not have yet is asked again every 3 days, for at most a month
CATCHUP_DAYS = 14  # a sync after this many quiet days is a catch-up: the new items fell somewhere in between, not today
LEGACY_SLUG = "iron-poedie"  # snapshots from the first version had no player name in the file name


def slug(name):
    return "-".join(name.lower().split())


def get_json(url, attempts=3):
    """Fetch JSON, retrying server errors (5xx) and network hiccups with a growing pause.
    Client errors such as 404 (unknown player) fail at once."""
    req = urllib.request.Request(url, headers=HEADERS)
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == attempts:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == attempts:
                raise
        time.sleep(10 * attempt)


def load_config():
    return json.loads((ROOT / "players.json").read_text(encoding="utf-8"))


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def save(player_slug, kind, payload):
    SNAP.mkdir(parents=True, exist_ok=True)
    (SNAP / f"{TODAY}-{player_slug}-{kind}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def save_hiscores(player_slug, raw):
    """Write today's hiscores file, unless the stats are the same as what it already holds
    (ranks shift all the time; they are not used, so they do not count as a change).
    Returns True when the file was written."""
    f = SNAP / f"{TODAY}-{player_slug}-hiscores.json"
    known = any((parse_name(g.name) or (0, 0, 0))[1:] == (player_slug, "hiscores") for g in SNAP.glob("*-hiscores.json"))
    if not known:
        # A new player: also keep this first state as yesterday's, so today's gains count from here
        # (otherwise today's file would be both the start and the end of their first day).
        day_before = (datetime.fromisoformat(TODAY) - timedelta(days=1)).date().isoformat()
        (SNAP / f"{day_before}-{player_slug}-hiscores.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    if f.exists():
        try:
            if compact_hiscores(json.loads(f.read_text(encoding="utf-8"))) == compact_hiscores(raw):
                return False
        except Exception:
            pass
    save(player_slug, "hiscores", raw)
    return True


def load_recent(player_slug):
    try:
        pts = json.loads((RECENT / f"{player_slug}.json").read_text(encoding="utf-8"))
        return pts if isinstance(pts, list) else []
    except Exception:
        return []


def add_recent(player_slug, stats):
    """Remember the player's stats with the time, but only when they changed. Points older than
    26 hours are dropped, except the newest of those (the state at the start of the 24-hour window)."""
    pts = load_recent(player_slug)
    if pts and pts[-1][1] == stats:
        return False
    pts.append([iso(NOW), stats])
    edge = NOW - timedelta(hours=26)
    old = [q for q in pts if parse_iso(q[0]) <= edge]
    pts = old[-1:] + [q for q in pts if parse_iso(q[0]) > edge]
    RECENT.mkdir(parents=True, exist_ok=True)
    (RECENT / f"{player_slug}.json").write_text(json.dumps(pts, ensure_ascii=False, separators=(",", ":")),
                                                encoding="utf-8")
    return True


def ago24(player_slug):
    """The player's stats as they were 24 hours ago (or the oldest we have, if the history is shorter)."""
    pts = load_recent(player_slug)
    if not pts:
        return None
    cutoff = NOW - timedelta(hours=24)
    before = [q for q in pts if parse_iso(q[0]) <= cutoff]
    t, stats = (before[-1] if before else pts[0])
    return dict(stats, t=t)


def timed_view(stats):
    """What the timeline needs a time for: levels, kill counts and the whole millions of XP."""
    return {"lv": dict(stats.get("lv", {})), "act": dict(stats.get("act", {})),
            "xm": {k: v // 1_000_000 for k, v in stats.get("xp", {}).items()}}


def times_diff(old, new):
    out = {}
    for part in ("lv", "act", "xm"):
        ch = {k: v for k, v in new[part].items() if old.get(part, {}).get(k) != v}
        if ch:
            out[part] = ch
    return out


def add_times(player_slug, stats):
    """Remember when the player's levels, kill counts or XP millions changed: per Dutch day a list of
    [time (UTC), only what changed]. A new file starts from the change points in data/recent."""
    f = TIMES / f"{player_slug}.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        data = None
    if not isinstance(data, dict) or "last" not in data:
        pts = load_recent(player_slug) or [[iso(NOW), stats]]
        data = {"last": timed_view(pts[0][1]), "days": {}}
        later = [(parse_iso(t), s) for t, s in pts[1:]]
    else:
        later = []
    later.append((NOW, stats))
    for when, st in later:
        view = timed_view(st)
        diff = times_diff(data["last"], view)
        if diff:
            day = when.astimezone(TZ).date().isoformat()
            data["days"].setdefault(day, []).append([iso(when), diff])
            data["last"] = view
    edge = (datetime.fromisoformat(TODAY) - timedelta(days=TIMES_DAYS)).date().isoformat()
    data["days"] = {d: v for d, v in sorted(data["days"].items()) if d > edge}
    TIMES.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def all_times():
    """Per Dutch day, per player slug: the change points of add_times (for history.json)."""
    out = {}
    for f in sorted(TIMES.glob("*.json")):
        try:
            days = json.loads(f.read_text(encoding="utf-8")).get("days", {})
        except Exception:
            continue
        for day, pts in days.items():
            out.setdefault(day, {})[f.stem] = pts
    return {d: out[d] for d in sorted(out)}


def temple_time(text):
    """TempleOSRS times are UTC, 'YYYY-MM-DD HH:MM:SS' -> 'YYYY-MM-DDTHH:MM:SSZ' (None when there is none)."""
    return text.replace(" ", "T") + "Z" if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", text or "") else None


def parse_name(filename):
    """'2026-12-05-2-hit-timmy-hiscores.json' -> ('2026-12-05', '2-hit-timmy', 'hiscores')."""
    stem = filename[:-5]
    day, rest = stem[:10], stem[11:]
    for kind in ("hiscores", "temple"):
        if rest == kind:
            return day, LEGACY_SLUG, kind
        if rest.endswith("-" + kind):
            return day, rest[: -len(kind) - 1], kind
    return None


def compact_hiscores(d):
    return {
        "xp": {s["name"]: s["xp"] for s in d.get("skills", []) if s.get("xp", -1) > 0},
        "lv": {s["name"]: s["level"] for s in d.get("skills", []) if s.get("level", -1) > 0},
        "act": {a["name"]: a["score"] for a in d.get("activities", []) if a.get("score", -1) > 0},
    }


def last_temple(player_slug):
    """The newest saved TempleOSRS snapshot of a player, or None."""
    files = sorted(SNAP.glob(f"*-{player_slug}-temple.json"))
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None


def fetch_temple(name, player_slug):
    """Save the player's TempleOSRS collection log, but only when it changed since the last save.
    Returns 'saved', 'unchanged' or 'not synced'. One extra request (recent drops) only after a change."""
    q = urllib.parse.quote(name)
    try:
        log = get_json(TEMPLE_CLOG_URL + q)
    except urllib.error.HTTPError as e:
        if e.code < 500:
            return "not synced"
        raise
    data = log.get("data") if isinstance(log, dict) else None
    if not isinstance(data, dict) or "items" not in data:
        return "not synced"  # e.g. {"error": {"Code": 402, "Message": "Player has not synced ..."}}
    prev = last_temple(player_slug)
    # Compare the items themselves: Temple's last_changed only moves for a new slot, not for a second copy
    # (two more Occult necklaces left it alone), so it can't tell us whether the log changed.
    counts = lambda raw: {k: v["count"] for k, v in temple_items(raw)[0].items()}
    if prev and counts(prev) == counts({"log": log}):
        return "unchanged"
    if prev is None:
        # A player's first sync: also keep it as yesterday's file. Snapshots are one file per day, so a second
        # sync later today would otherwise overwrite it, and the drops in between could never be found.
        day_before = (datetime.fromisoformat(TODAY) - timedelta(days=1)).date().isoformat()
        (SNAP / f"{day_before}-{player_slug}-temple.json").write_text(
            json.dumps({"log": log, "recent": None}, ensure_ascii=False), encoding="utf-8")
    time.sleep(1.5)
    try:
        recent = get_json(TEMPLE_RECENT_URL + q)
    except Exception as e:
        print(f"{name}: TempleOSRS recent items failed ({e})", file=sys.stderr)
        recent = None
    save(player_slug, "temple", {"log": log, "recent": recent})
    return "saved"


CLOG_META_FILE = DATA / "clog_meta.json"


def clog_meta(refresh):
    """{"cats": {category: [item id, ...]}, "names": {item id: name}} from TempleOSRS; refreshed at most once a day
    (only on a TempleOSRS run), the old copy is kept when Temple does not answer."""
    try:
        meta = json.loads(CLOG_META_FILE.read_text(encoding="utf-8"))
    except Exception:
        meta = {}
    if refresh and meta.get("day") != TODAY:
        try:
            groups = get_json(TEMPLE_CATS_URL)
            time.sleep(1.5)
            names = get_json(TEMPLE_ITEMS_URL).get("items") or {}
            cats = {c: [str(i) for i in ids] for g in groups.values() if isinstance(g, dict) for c, ids in g.items()}
            if cats and names:
                meta = {"day": TODAY, "cats": cats, "names": {str(k): v for k, v in names.items()}}
                CLOG_META_FILE.write_text(json.dumps(meta, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8")
        except Exception as e:
            print(f"TempleOSRS collection log list failed ({e})", file=sys.stderr)
    return meta


def compact_temple(raw):
    """Latest TempleOSRS state of one player for history.json: total, last sync, every obtained
    item as id -> [count, 'YYYY-MM-DD', category], and recent drops. Items in the player's first
    sync all carry that sync date; only the recent list has real drop dates."""
    d = (raw.get("log") or {}).get("data") or {}
    items, names, times = {}, {}, {}
    for cat, lst in (d.get("items") or {}).items():
        for it in lst or []:
            if not it.get("count"):
                continue
            iid = str(it["id"])
            items.setdefault(iid, [it["count"], (it.get("date") or "")[:10], cat])
            if iid not in times and temple_time(it.get("date")):
                times[iid] = temple_time(it.get("date"))
            if it.get("name"):
                names[iid] = it["name"]
    recent = []
    for it in ((raw.get("recent") or {}).get("data") or []):
        recent.append({"id": it.get("id"), "date": it.get("date"), "notable": bool(it.get("notable_item"))})
        if it.get("id") and it.get("name"):
            names[str(it["id"])] = it["name"]
    out = {"total": d.get("total_collections_finished"), "of": d.get("total_collections_available"),
           "checked": d.get("last_checked"), "changed": d.get("last_changed"),
           "items": items, "recent": recent, "times": times}
    return out, names


# ---------- Drop of the month ----------

def temple_items(raw):
    """All obtained items of a TempleOSRS snapshot: id -> {count, date, cats, name}."""
    d = (raw.get("log") or {}).get("data") or {}
    out = {}
    for cat, lst in (d.get("items") or {}).items():
        for it in lst or []:
            if not it.get("count"):
                continue
            e = out.setdefault(str(it["id"]), {"count": it["count"], "date": (it.get("date") or "")[:10],
                                               "t": temple_time(it.get("date")), "cats": [], "name": it.get("name") or ""})
            e["cats"].append(cat)
    return out, (d.get("last_changed") or "")[:10]


def temple_syncs():
    """Per player slug: the day of each saved TempleOSRS sync (Temple's last_checked), oldest first,
    with a flag for catch-ups (CATCHUP_DAYS or more after the previous sync) and the sync's time (UTC ISO or None)."""
    out = {}
    for f in sorted(SNAP.glob("*-temple.json")):
        parsed = parse_name(f.name)
        if not parsed:
            continue
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        d = (raw.get("log") or {}).get("data") or {}
        synced = (d.get("last_checked") or "")[:10] or (d.get("last_changed") or "")[:10] or f.name[:10]
        lst = out.setdefault(parsed[1], [])
        catchup = bool(lst) and (datetime.fromisoformat(synced) - datetime.fromisoformat(lst[-1][0])).days >= CATCHUP_DAYS
        lst.append((synced, catchup, temple_time(d.get("last_checked"))))
    return out


def find_drops():
    """All drops since tracking started, by comparing each player's TempleOSRS snapshots in order.
    A drop is a new item or a higher count. The first snapshot of a player has no drops (we cannot know
    when those items were really obtained). New items carry Temple's own date; a higher count of an
    item the player already had gets the day of the sync that shows it (Temple's last_checked). A sync after CATCHUP_DAYS or
    more without one is a catch-up and has no drops either: Temple dates all its items on the sync day."""
    per_player = {}
    for f in sorted(SNAP.glob("*-temple.json")):
        parsed = parse_name(f.name)
        if parsed:
            per_player.setdefault(parsed[1], []).append(f)
    drops = []
    for pslug, files in per_player.items():
        prev, prev_synced = None, ""
        for f in files:
            try:
                raw = json.loads(f.read_text(encoding="utf-8"))
                items, changed = temple_items(raw)
            except Exception:
                continue
            # The day of the sync: Temple's last_checked (last_changed only moves for new slots).
            checked_t = temple_time(((raw.get("log") or {}).get("data") or {}).get("last_checked"))
            synced = (checked_t or "")[:10] or changed or f.name[:10]
            catchup = bool(prev_synced and
                           (datetime.fromisoformat(synced) - datetime.fromisoformat(prev_synced)).days >= CATCHUP_DAYS)
            if prev is not None and not catchup:
                for iid, e in items.items():
                    before = prev.get(iid, {}).get("count", 0)
                    if e["count"] > before:
                        date = e["date"] if before == 0 and e["date"] else synced
                        dr = {"p": pslug, "id": int(iid), "d": date, "q": e["count"] - before,
                              "name": e["name"], "cats": e["cats"]}
                        # The time (UTC): Temple's own time of a new item, else the time of the sync that showed
                        # the higher count (Temple's last_checked; with several syncs in between, the latest one).
                        t = e["t"] if before == 0 else checked_t
                        if t and t[:10] == date:
                            dr["t"] = t
                        drops.append(dr)
            prev, prev_synced = items, synced
    return drops


def norm(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def parse_rarity(text):
    """'1/1,133' -> 1133.0, '2/60' -> 30.0; anything else (Always, Varies, Very rare) -> None."""
    m = re.fullmatch(r"~?\s*([\d.,]+)\s*/\s*([\d.,]+)", (text or "").strip())
    if not m:
        return None
    a, b = (float(x.replace(",", "")) for x in m.groups())
    return b / a if a > 0 else None


def wiki_rows(name):
    q = "bucket('dropsline').select('page_name','drop_json').where('item_name','%s').limit(200).run()" % name.replace("'", "\\'")
    rows = []
    for r in (get_json(WIKI_DROPS_URL + urllib.parse.quote(q)).get("bucket") or []):
        try:
            j = json.loads(r.get("drop_json") or "{}")
        except Exception:
            continue
        rarity = (j.get("Rarity") or "").strip()
        rows.append({"page": r.get("page_name") or "", "from": j.get("Dropped from") or "", "n": parse_rarity(rarity),
                     "single": rarity.lstrip("~ ").startswith("1/")})
    return rows


def per_casket(n, page, name=""):
    """A per-roll '1 in n' from a casket table as '1 in N' per casket: 1 - average of (1 - 1/n)^rolls."""
    m = CASKET_RE.fullmatch((page or "").strip())
    rolls = CASKET_ROLLS.get(m.group(1).lower()) if m else None
    if not n or not rolls or name.lower() == "bloodhound":
        return n
    lo, hi = rolls
    miss = sum((1 - 1 / n) ** r for r in range(lo, hi + 1)) / (hi - lo + 1)
    return 1 / (1 - miss)


def wiki_rate(name, cats):
    """'1 in N' for an item, from the source that fits its collection log category, or (None, '')."""
    low = name.lower()
    if low in RATE_OVERRIDES:
        return RATE_OVERRIDES[low]
    base = re.sub(r"\s*\(uncut\)$", "", low)
    rows = wiki_rows(name)
    if not rows and base != low:  # the log says "(uncut)", the Wiki's chest tables "(uncharged)"
        rows = wiki_rows(name[: len(base)] + " (uncharged)")
    rows = [r for r in rows if r["n"] and "entrana" not in r["from"].lower()]
    own = [c for c in cats if c not in ("all_pets", "third_age", "skilling_pets")] or list(cats)
    pick = []
    for c in own:
        tier = c[: -len("_treasure_trails")] if c.endswith("_treasure_trails") else None
        if tier in CLUE_TIERS:  # a clue item counts with the rate of that tier's casket
            pick = [r for r in rows if r["page"].lower() == f"reward casket ({tier})"]
        elif c == "shared_treasure_trail_rewards":
            pick = [r for r in rows if r["page"].lower().startswith("reward casket")]
        elif c in RAID_PURPLE:
            factor, purples = RAID_PURPLE[c]
            raid = [r for r in rows if "chest" in r["page"].lower()]
            normal = [r for r in raid if "normal mode" in r["from"].lower()] or raid
            if base in purples and normal:
                pick = [dict(r, n=r["n"] * factor) for r in normal]
            else:
                pick = normal
        else:
            pick = [r for r in rows if norm(r["page"]) and (norm(r["page"]) in c or c in norm(r["page"]))]
        if pick:
            break
    # No source matches the category: take the most common ordinary source. Rows like "12/128" are
    # usually sub-tables (Unsired, raid chests) that would make an item look far too common.
    pick = pick or [r for r in rows if r["single"]] or rows
    if not pick:
        return None, ""
    pick = [dict(r, n=per_casket(r["n"], r["page"], name)) for r in pick]
    best = min(pick, key=lambda r: r["n"])
    return round(best["n"]), best["page"]


def update_drop_info(drops):
    """Look up drop rates and GE prices for drops we have not priced yet; saved in data/drops.json.
    The price is the one seen when we first notice the drop, so a winner does not change later."""
    try:
        info = json.loads(DROPS_FILE.read_text(encoding="utf-8"))
    except Exception:
        info = {}
    rates, prices = info.setdefault("rates", {}), info.setdefault("prices", {})
    changed, asked = False, 0
    if not info.get("perCasket"):  # rates saved before December 2026 were per roll for clue items: convert once
        for dr in drops:
            r = rates.get(str(dr["id"]))
            if r and r[0] and CASKET_RE.fullmatch(r[1] or ""):
                r[0] = round(per_casket(r[0], r[1], dr["name"]))
        info["perCasket"] = changed = True
    for r in rates.values():  # unknown from before retries existed: their month starts now
        if not r[0] and len(r) < 4:
            r[2:] = [TODAY, TODAY]
            changed = True

    def days_since(day):
        return (datetime.fromisoformat(TODAY) - datetime.fromisoformat(day)).days

    def due(key):
        """New items, and items without a rate yet (new in the game, the Wiki not filled in): those every
        RATE_RETRY_DAYS days, until RATE_GIVE_UP_DAYS after the first try. Saved as [n, src, first try, last try]."""
        r = rates.get(key)
        if r is None:
            return True
        if r[0]:
            return False
        return days_since(r[3]) >= RATE_RETRY_DAYS and days_since(r[2]) < RATE_GIVE_UP_DAYS

    for dr in drops:
        key = str(dr["id"])
        if asked >= 40 or not due(key):
            continue
        try:
            n, src = wiki_rate(dr["name"], dr["cats"])
            first = rates[key][2] if key in rates and len(rates[key]) > 2 else TODAY
            rates[key] = [n, src] if n else [n, src, first, TODAY]
            changed = True
        except Exception as e:
            print(f"Wiki drop rate for {dr['name']} failed ({e})", file=sys.stderr)
        asked += 1
        time.sleep(1)
    todo = [dr for dr in drops if f"{dr['p']}|{dr['id']}|{dr['d']}" not in prices]
    if todo:
        try:
            latest = get_json(WIKI_PRICES_URL).get("data") or {}
            for dr in todo:
                pr = latest.get(str(dr["id"])) or {}
                vals = [v for v in (pr.get("high"), pr.get("low")) if v]
                prices[f"{dr['p']}|{dr['id']}|{dr['d']}"] = round(sum(vals) / len(vals)) if vals else 0  # 0 = untradeable
            changed = True
        except Exception as e:
            print(f"Wiki prices failed ({e})", file=sys.stderr)
    # prices are kept for good: the archive and the player pages show drops of every month
    if changed:
        DROPS_FILE.write_text(json.dumps(info, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8")
    return info


# Item pictures: the page shows "<Item name>.png" from the Wiki. For items whose Wiki file has another name
# (variants like "(t)", charges, other capitals) the right file is looked up once and kept in data/images.json
# (item id -> file name, "" when the Wiki has none). history.json gets them as clogImg (only the ones that differ).
IMAGES_FILE = DATA / "images.json"
WIKI_API = "https://oldschool.runescape.wiki/api.php?format=json&"
IMAGE_LOOKUPS_PER_RUN = 80  # bucket lookups per run, so the first fill is spread over a few runs


def wiki_files(files):
    """Which of these file names exist on the Wiki: {asked: real file name} (redirects followed)."""
    found = {}
    for i in range(0, len(files), 50):
        part = files[i:i + 50]
        q = get_json(WIKI_API + "action=query&prop=imageinfo&redirects=1&titles=" +
                     urllib.parse.quote("|".join("File:" + f for f in part)))["query"]
        alias = {}
        for kind in ("normalized", "redirects"):
            for x in q.get(kind) or []:
                alias[x["from"]] = x["to"]
        ok = {pg["title"] for pg in (q.get("pages") or {}).values() if pg.get("imageinfo")}
        for f in part:
            t = "File:" + f
            for _ in range(3):
                t = alias.get(t, t)
            if t in ok:
                found[f] = t[len("File:"):]
        time.sleep(0.5)
    return found


def wiki_item_image(iid, name):
    """The inventory picture named in the Wiki's item infobox, looked up by item id, else by name."""
    for field, val in (("item_id", str(iid)), ("item_name", name)):
        q = "bucket('infobox_item').select('image').where('%s','%s').limit(5).run()" % (field, val.replace("'", "\\'"))
        rows = get_json(WIKI_API + "action=bucket&query=" + urllib.parse.quote(q)).get("bucket") or []
        time.sleep(0.5)
        for r in rows:
            img = r.get("image")
            for v in (img if isinstance(img, list) else [img]):
                m = re.search(r"File:([^\]|]+\.(?:png|gif))", str(v or ""))
                if m:
                    return m.group(1).strip().replace("_", " ")
    return None


def update_clog_images(names):
    """item id -> Wiki file name for every collection log item; only unknown items are asked."""
    try:
        cache = json.loads(IMAGES_FILE.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    todo = {i: n for i, n in names.items() if str(i) not in cache}
    if not todo:
        return cache
    plain = wiki_files([n + ".png" for n in todo.values()])
    lookups = 0
    for i, n in todo.items():
        if n + ".png" in plain:
            cache[str(i)] = plain[n + ".png"]
            continue
        if lookups >= IMAGE_LOOKUPS_PER_RUN:
            continue  # next run
        lookups += 1
        f = wiki_item_image(i, n)
        tries = [f] if f else []
        base = re.sub(r"\s*\([^)]*\)$", "", n)
        if base != n:
            tries.append(base + ".png")  # "Black mask (10)" -> "Black mask"
        hit = wiki_files(tries) if tries else {}
        cache[str(i)] = next((hit[t] for t in tries if t in hit), "")
    IMAGES_FILE.write_text(json.dumps(cache, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8")
    return cache


def clog_images(names):
    """For history.json: only the items whose picture is not simply "<name>.png"."""
    try:
        cache = update_clog_images(names)
    except Exception as e:
        print(f"Wiki item pictures failed ({e})", file=sys.stderr)
        try:
            cache = json.loads(IMAGES_FILE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    return {i: cache[str(i)] for i, n in names.items() if str(i) in cache and cache[str(i)] != n + ".png"}


def drops_for_history(drops, info):
    """All drops with their rate (1 in n) and GE price (0 = untradeable)."""
    rates, prices = info.get("rates", {}), info.get("prices", {})
    out = []
    for dr in drops:
        n, src = (rates.get(str(dr["id"])) or [None, ""])[:2]
        out.append({"p": dr["p"], "id": dr["id"], "d": dr["d"], "q": dr["q"], "n": n, "src": src,
                    "gp": prices.get(f"{dr['p']}|{dr['id']}|{dr['d']}")})
        if dr.get("t"):
            out[-1]["t"] = dr["t"]
    return out


def record_competition():
    """Remember every competition from competition.json in data/competitions.json (one per month), so the
    archive still knows last month's competition after competition.json was changed for the new month."""
    f = DATA / "competitions.json"
    try:
        comps = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        comps = []
    try:
        cur = json.loads((ROOT / "competition.json").read_text(encoding="utf-8"))
    except Exception:
        cur = None
    if cur and cur.get("metric") and (cur.get("month") or cur.get("start")):
        key = cur.get("month") or cur.get("start")
        entry = {k: cur[k] for k in ("name", "metric", "month", "start", "end") if cur.get(k)}
        new = [c for c in comps if (c.get("month") or c.get("start")) != key] + [entry]
        new.sort(key=lambda c: c.get("month") or c.get("start"))
        if new != comps:
            DATA.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
            comps = new
    return comps


def update_latest_pet(found):
    """The clan's newest pet, kept in data/drops.json as {p, id, d}. It only moves when a new pet drop
    (an item in the all_pets or skilling_pets log category) is at least as recent as the stored one.
    The first value (iron poedie's Skotos, 15 Nov 2026) was set by hand, from before pets were tracked."""
    try:
        info = json.loads(DROPS_FILE.read_text(encoding="utf-8"))
    except Exception:
        info = {}
    cur = info.get("latestPet")
    new = cur
    for dr in found:
        if {"all_pets", "skilling_pets"} & set(dr.get("cats") or []) and (not new or dr["d"] >= new["d"]):
            new = {"p": dr["p"], "id": dr["id"], "d": dr["d"]}
    if new != cur:
        info["latestPet"] = new
        DROPS_FILE.write_text(json.dumps(info, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8")
    return new


def build_history(config, drops=None, latest_pet=None, meta=None):
    meta = meta or {}
    days, clogs, clog_names = {}, {}, dict(meta.get("names") or {})
    for f in sorted(SNAP.glob("*.json")):
        parsed = parse_name(f.name)
        if not parsed:
            continue
        day, pslug, kind = parsed
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if kind == "temple":
            # Only the newest state per player is kept (files are sorted by date, so later wins).
            clogs[pslug], names = compact_temple(raw)
            clog_names.update(names)
            continue
        entry = days.setdefault(day, {}).setdefault(pslug, {})
        if kind == "hiscores":
            entry.update(compact_hiscores(raw))
        # older "runeprofile" snapshots are no longer read (RuneProfile was dropped in December 2026)
    # The timeline only shows log items from syncs we saw ourselves: not from before tracking started
    # ("since", the first saved sync) and not from catch-up syncs (their items fell somewhere in between).
    for pslug, syncs in temple_syncs().items():
        if pslug in clogs:
            clogs[pslug]["since"] = syncs[0][0]
            # The exact time of that first sync: items that came in later on the same day still count.
            if syncs[0][2]:
                clogs[pslug]["sinceT"] = syncs[0][2]
            clogs[pslug]["catchup"] = [d for d, c, _ in syncs if c]
    # The time (UTC "HH:MM") of items that came in after tracking started, as a 4th value: [count, date, category, time].
    for c in clogs.values():
        times = c.pop("times", {})
        for iid, v in c["items"].items():
            t = times.get(iid)
            if t and t[:10] == v[1] and (v[1] > c.get("since", "9999") or t > c.get("sinceT", "9999")):
                v.append(t[11:16])
    players = [{"name": p["name"], "type": p.get("type", "main"), "slug": slug(p["name"])}
               for p in config["players"]]
    out = {"clan": config.get("clan", ""), "players": players,
           # One entry per Dutch calendar day: the last state seen that day (for today: the latest).
           "days": [{"date": d, "p": days[d]} for d in sorted(days)],
           # Per player slug: the stats of 24 hours ago, with "t" = when they were seen (UTC).
           "ago24": {p["slug"]: a for p in players if (a := ago24(p["slug"]))},
           # TempleOSRS collection logs per player slug, and item id -> name for all of them.
           "clogs": clogs, "clogNames": clog_names,
           # Every log category with all its item ids in the in-game order (TempleOSRS), so a boss shows every slot.
           "clogCats": meta.get("cats") or {},
           # item id -> Wiki picture for items whose file is not "<name>.png" ("" = the Wiki has none).
           "clogImg": clog_images(clog_names),
           # All drops since tracking started (Drop of the month, archive, player pages; see find_drops).
           "drops": drops or [],
           # The clan's newest pet, whatever the month (see update_latest_pet).
           "latestPet": latest_pet,
           # Every monthly competition seen in competition.json, oldest first (see record_competition).
           "competitions": record_competition(),
           # Per Dutch day, per player slug: when levels, kill counts and XP millions changed (see add_times).
           "times": all_times()}
    DATA.mkdir(parents=True, exist_ok=True)
    f = DATA / "history.json"
    try:
        old = json.loads(f.read_text(encoding="utf-8"))
        old.pop("updated", None)
        if old == out:
            return False  # nothing new: leave the file (and the repo) alone
    except Exception:
        pass
    out["updated"] = iso(NOW)
    f.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return True


def save_sync(hiscores_ok, temple_ok, players):
    """data/sync.json: the time of the last run that got an answer from each source (the hiscores every hour,
    TempleOSRS every 3 hours), with how many players worked. Small on purpose: the page reads it on demand."""
    try:
        old = json.loads(SYNC_FILE.read_text(encoding="utf-8"))
    except Exception:
        old = {}
    out = {k: old[k] for k in ("hiscores", "temple") if isinstance(old.get(k), dict)}
    if hiscores_ok:
        out["hiscores"] = {"t": iso(NOW), "ok": hiscores_ok, "of": players}
    if temple_ok is not None:
        out["temple"] = {"t": iso(NOW), "ok": temple_ok, "of": players}
    SYNC_FILE.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")


def main():
    config = load_config()
    SNAP.mkdir(parents=True, exist_ok=True)
    failed = []
    temple_ok, temple_failed = 0, 0
    do_temple = NOW.hour % TEMPLE_EVERY_HOURS == 0 or os.environ.get("FORCE_TEMPLE") == "1"
    for p in config["players"]:
        name, ptype = p["name"], p.get("type", "main")
        if ptype not in HISCORE_URLS:
            print(f"{name}: unknown type '{ptype}'", file=sys.stderr)
            failed.append(name)
            continue
        q = urllib.parse.quote(name)
        try:
            raw = get_json(HISCORE_URLS[ptype] + q)
            changed = save_hiscores(slug(name), raw)
            add_recent(slug(name), compact_hiscores(raw))
            add_times(slug(name), compact_hiscores(raw))
            print(f"{name}: hiscores {'changed' if changed else 'unchanged'}")
        except Exception as e:
            print(f"{name}: hiscores failed ({e})", file=sys.stderr)
            failed.append(name)
        time.sleep(1.5)
        if do_temple:
            try:  # optional source: never makes the run fail
                res = fetch_temple(name, slug(name))
                temple_ok += res != "not synced"
                print(f"{name}: TempleOSRS {res}")
            except Exception as e:
                temple_failed += 1
                print(f"{name}: TempleOSRS failed ({e})", file=sys.stderr)
            time.sleep(1.5)
    drops, latest_pet = [], None
    try:  # Drop of the month is optional: a Wiki hiccup never fails the run
        found = find_drops()
        drops = drops_for_history(found, update_drop_info(found))
        latest_pet = update_latest_pet(found)
    except Exception as e:
        print(f"Drop of the month failed ({e})", file=sys.stderr)
    print("history.json " + ("updated" if build_history(config, drops, latest_pet, clog_meta(do_temple)) else "unchanged"))
    # TempleOSRS counts as checked when it answered for at least one player (players who never synced get a clean "no").
    n = len(config["players"])
    save_sync(n - len(failed), (temple_ok if temple_failed < n else None) if do_temple else None, n)
    # A single player failing (hiscores hiccup, renamed account) is only logged, so an hourly run
    # does not send a failure e-mail every hour. The run fails only when nobody could be fetched.
    sys.exit(1 if failed and len(failed) == len(config["players"]) else 0)


if __name__ == "__main__":
    main()
