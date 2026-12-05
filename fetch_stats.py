#!/usr/bin/env python3
"""Haalt dagelijks de Ironman-hiscores (en optioneel RuneProfile) op en bewaart ze."""
import json, sys, urllib.parse, urllib.request
from datetime import date
from pathlib import Path

PLAYER = "iron poedie"
HISCORES_URL = ("https://secure.runescape.com/m=hiscore_oldschool_ironman/"
                "index_lite.json?player=" + urllib.parse.quote(PLAYER))
# Community-API, niet officieel: controleer of dit adres nog klopt.
RUNEPROFILE_URL = "https://api.runeprofile.com/v1/accounts/" + urllib.parse.quote(PLAYER)

DATA = Path(__file__).parent / "data"
SNAP = DATA / "snapshots"
HEADERS = {"User-Agent": "osrs-progress-tracker (persoonlijk project, 1 verzoek per dag)"}


def get_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def save(name, payload):
    SNAP.mkdir(parents=True, exist_ok=True)
    (SNAP / f"{date.today().isoformat()}-{name}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def rp_extra(day):
    """Haalt de samenvattingscijfers uit de RuneProfile-snapshot van dezelfde dag."""
    f = SNAP / f"{day}-runeprofile.json"
    if not f.exists():
        return {}
    try:
        r = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    clog = r.get("collectionLog") or {}
    if clog.get("obtained") is not None:
        out["Collection log: items"] = clog["obtained"]
    q = r.get("quests") or {}
    if q.get("completed") is not None:
        out["Quests voltooid"] = q["completed"]
    if q.get("earnedPoints") is not None:
        out["Quest points"] = q["earnedPoints"]
    cas = r.get("combatAchievements") or []
    for c in cas:
        out["Combat achievements: " + c["name"]] = c.get("completed")
    if cas:
        out["Combat achievements: totaal"] = sum(c.get("completed") or 0 for c in cas)
    dia = r.get("achievementDiaries") or []
    if dia:
        out["Diary-taken: totaal"] = sum(d.get("completed") or 0 for d in dia)
    return {k: v for k, v in out.items() if v is not None}


def build_history():
    """Voegt alle snapshots samen tot data/history.json voor de webpagina."""
    days = []
    for f in sorted(SNAP.glob("*-hiscores.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        days.append({
            "date": f.name[:10],
            "skills": {s["name"]: {"xp": s.get("xp"), "level": s.get("level"), "rank": s.get("rank")}
                       for s in d.get("skills", [])},
            "activities": {a["name"]: {"score": a.get("score"), "rank": a.get("rank")}
                           for a in d.get("activities", [])},
            "extra": rp_extra(f.name[:10]),
        })
    (DATA / "history.json").write_text(
        json.dumps({"player": PLAYER, "days": days}, ensure_ascii=False), encoding="utf-8")


def main():
    ok = True
    SNAP.mkdir(parents=True, exist_ok=True)
    try:
        save("hiscores", get_json(HISCORES_URL))
    except Exception as e:
        print("Hiscores mislukt:", e, file=sys.stderr)
        ok = False
    try:
        save("runeprofile", get_json(RUNEPROFILE_URL))
    except Exception as e:  # mag falen zonder de rest te breken
        print("RuneProfile mislukt (wordt overgeslagen):", e, file=sys.stderr)
    build_history()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
