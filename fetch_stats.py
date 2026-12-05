#!/usr/bin/env python3
"""Hourly snapshot of the hiscores (and the TempleOSRS collection log) for every player in players.json.

Storage stays small:
- data/snapshots/<day>-<player>-hiscores.json: one file per player per Dutch calendar day. Every run overwrites
  today's file, but only when the stats changed, so each day ends up holding that day's final state.
- data/recent/<player>.json: change points of the last ~26 hours, only used to work out "the last 24 hours".
- data/history.json is only rewritten when something in it changed, so a quiet hour means no commit.
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
DATA = ROOT / "data"
SNAP = DATA / "snapshots"
RECENT = DATA / "recent"
HEADERS = {"User-Agent": "cape-cc-progress-tracker (clan fan site, 1 request per player per hour)"}
TZ = ZoneInfo("Europe/Amsterdam")  # the clan's day starts at midnight Dutch time
NOW = datetime.now(timezone.utc).replace(microsecond=0)
TODAY = NOW.astimezone(TZ).date().isoformat()
TEMPLE_EVERY_HOURS = 3  # the collection log changes less often; be extra kind to TempleOSRS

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
    if prev and ((prev.get("log") or {}).get("data") or {}).get("last_changed") == data.get("last_changed"):
        return "unchanged"
    time.sleep(1.5)
    try:
        recent = get_json(TEMPLE_RECENT_URL + q)
    except Exception as e:
        print(f"{name}: TempleOSRS recent items failed ({e})", file=sys.stderr)
        recent = None
    save(player_slug, "temple", {"log": log, "recent": recent})
    return "saved"


def compact_temple(raw):
    """Latest TempleOSRS state of one player for history.json: total, last sync, every obtained
    item as id -> [count, 'YYYY-MM-DD', category], and recent drops. Items in the player's first
    sync all carry that sync date; only the recent list has real drop dates."""
    d = (raw.get("log") or {}).get("data") or {}
    items, names = {}, {}
    for cat, lst in (d.get("items") or {}).items():
        for it in lst or []:
            if not it.get("count"):
                continue
            iid = str(it["id"])
            items.setdefault(iid, [it["count"], (it.get("date") or "")[:10], cat])
            if it.get("name"):
                names[iid] = it["name"]
    recent = []
    for it in ((raw.get("recent") or {}).get("data") or []):
        recent.append({"id": it.get("id"), "date": it.get("date"), "notable": bool(it.get("notable_item"))})
        if it.get("id") and it.get("name"):
            names[str(it["id"])] = it["name"]
    out = {"total": d.get("total_collections_finished"), "of": d.get("total_collections_available"),
           "checked": d.get("last_checked"), "changed": d.get("last_changed"),
           "items": items, "recent": recent}
    return out, names


def build_history(config):
    days, clogs, clog_names = {}, {}, {}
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
    players = [{"name": p["name"], "type": p.get("type", "main"), "slug": slug(p["name"])}
               for p in config["players"]]
    out = {"clan": config.get("clan", ""), "players": players,
           # One entry per Dutch calendar day: the last state seen that day (for today: the latest).
           "days": [{"date": d, "p": days[d]} for d in sorted(days)],
           # Per player slug: the stats of 24 hours ago, with "t" = when they were seen (UTC).
           "ago24": {p["slug"]: a for p in players if (a := ago24(p["slug"]))},
           # TempleOSRS collection logs per player slug, and item id -> name for all of them.
           "clogs": clogs, "clogNames": clog_names}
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


def main():
    config = load_config()
    SNAP.mkdir(parents=True, exist_ok=True)
    failed = []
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
            print(f"{name}: hiscores {'changed' if changed else 'unchanged'}")
        except Exception as e:
            print(f"{name}: hiscores failed ({e})", file=sys.stderr)
            failed.append(name)
        time.sleep(1.5)
        if do_temple:
            try:  # optional source: never makes the run fail
                print(f"{name}: TempleOSRS {fetch_temple(name, slug(name))}")
            except Exception as e:
                print(f"{name}: TempleOSRS failed ({e})", file=sys.stderr)
            time.sleep(1.5)
    print("history.json " + ("updated" if build_history(config) else "unchanged"))
    # A single player failing (hiscores hiccup, renamed account) is only logged, so an hourly run
    # does not send a failure e-mail every hour. The run fails only when nobody could be fetched.
    sys.exit(1 if failed and len(failed) == len(config["players"]) else 0)


if __name__ == "__main__":
    main()
