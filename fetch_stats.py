#!/usr/bin/env python3
"""Nightly snapshot of the hiscores (and RuneProfile) for every player in players.json."""
import json, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data"
SNAP = DATA / "snapshots"
HEADERS = {"User-Agent": "cape-cc-progress-tracker (personal project, 1 request per player per day)"}

HISCORE_URLS = {
    "main":     "https://secure.runescape.com/m=hiscore_oldschool/index_lite.json?player=",
    "ironman":  "https://secure.runescape.com/m=hiscore_oldschool_ironman/index_lite.json?player=",
    "hardcore": "https://secure.runescape.com/m=hiscore_oldschool_hardcore_ironman/index_lite.json?player=",
    "ultimate": "https://secure.runescape.com/m=hiscore_oldschool_ultimate/index_lite.json?player=",
}
# Community API, not official: check that this address still works.
RUNEPROFILE_URL = "https://api.runeprofile.com/v1/accounts/"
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


def save(player_slug, kind, payload):
    SNAP.mkdir(parents=True, exist_ok=True)
    (SNAP / f"{date.today().isoformat()}-{player_slug}-{kind}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def parse_name(filename):
    """'2026-12-05-2-hit-timmy-hiscores.json' -> ('2026-12-05', '2-hit-timmy', 'hiscores')."""
    stem = filename[:-5]
    day, rest = stem[:10], stem[11:]
    for kind in ("hiscores", "runeprofile", "temple"):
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


def compact_runeprofile(r):
    out = {}
    clog = r.get("collectionLog") or {}
    if clog.get("obtained") is not None:
        out["clog"] = clog["obtained"]
        out["clogTotal"] = clog.get("total")
    cas = r.get("combatAchievements") or []
    if cas:
        out["ca"] = {c["name"]: c.get("completed", 0) for c in cas}
        out["caTotal"] = {c["name"]: c.get("total", 0) for c in cas}
    q = r.get("quests") or {}
    if q.get("completed") is not None:
        out["quests"] = q["completed"]
    dia = r.get("achievementDiaries") or []
    if dia:
        out["diaries"] = sum(d.get("completed", 0) for d in dia)
    out["updated"] = r.get("updatedAt")
    return out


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
        else:
            entry["rp"] = compact_runeprofile(raw)
    players = [{"name": p["name"], "type": p.get("type", "main"), "slug": slug(p["name"])}
               for p in config["players"]]
    out = {"clan": config.get("clan", ""), "players": players,
           "days": [{"date": d, "p": days[d]} for d in sorted(days)],
           # TempleOSRS collection logs per player slug, and item id -> name for all of them.
           "clogs": clogs, "clogNames": clog_names}
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "history.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")),
                                       encoding="utf-8")


def main():
    config = load_config()
    SNAP.mkdir(parents=True, exist_ok=True)
    failed = []
    for p in config["players"]:
        name, ptype = p["name"], p.get("type", "main")
        if ptype not in HISCORE_URLS:
            print(f"{name}: unknown type '{ptype}'", file=sys.stderr)
            failed.append(name)
            continue
        q = urllib.parse.quote(name)
        try:
            save(slug(name), "hiscores", get_json(HISCORE_URLS[ptype] + q))
        except Exception as e:
            print(f"{name}: hiscores failed ({e})", file=sys.stderr)
            failed.append(name)
        time.sleep(1.5)
        try:
            save(slug(name), "runeprofile", get_json(RUNEPROFILE_URL + q))
        except urllib.error.HTTPError as e:
            if e.code != 404:
                print(f"{name}: RuneProfile failed ({e})", file=sys.stderr)
        except Exception as e:
            print(f"{name}: RuneProfile failed ({e})", file=sys.stderr)
        time.sleep(1.5)
        try:  # optional source: never makes the run fail
            print(f"{name}: TempleOSRS {fetch_temple(name, slug(name))}")
        except Exception as e:
            print(f"{name}: TempleOSRS failed ({e})", file=sys.stderr)
        time.sleep(1.5)
    build_history(config)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
