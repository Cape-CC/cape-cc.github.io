# Cape CC leaderboards

A fan-made progress tracker and leaderboard site for the Old School RuneScape clan **Cape CC**.

**Live site:** https://cape-cc.github.io

- `players.json` lists the clan members and their account type. Add or remove players here.
- Every hour a GitHub Action (`.github/workflows/snapshot.yml`) runs `fetch_stats.py`, which saves a snapshot of each player's hiscores (and, every 3 hours, the TempleOSRS collection log, when available) and rebuilds `data/history.json`. It only commits when something changed.
- `index.html` is the whole site: the monthly competition, five leaderboards, clan insights and per-player progress. No build step.
- `competition.json` holds the current monthly competition.

Not affiliated with Jagex. Old School RuneScape is a trademark of Jagex Ltd.
