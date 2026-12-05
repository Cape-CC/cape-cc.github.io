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
    for kind in ("hiscores", "runeprofile"):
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


def build_history(config):
    days = {}
    for f in sorted(SNAP.glob("*.json")):
        parsed = parse_name(f.name)
        if not parsed:
            continue
        day, pslug, kind = parsed
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        entry = days.setdefault(day, {}).setdefault(pslug, {})
        if kind == "hiscores":
            entry.update(compact_hiscores(raw))
        else:
            entry["rp"] = compact_runeprofile(raw)
    players = [{"name": p["name"], "type": p.get("type", "main"), "slug": slug(p["name"])}
               for p in config["players"]]
    out = {"clan": config.get("clan", ""), "players": players,
           "days": [{"date": d, "p": days[d]} for d in sorted(days)]}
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
    build_history(config)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
