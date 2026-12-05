# Cape CC leaderboards

A fan-made progress tracker and leaderboard site for the Old School RuneScape clan **Cape CC**.

**Live site:** https://cape-cc.github.io

- `players.json` lists the clan members and their account type. Add or remove players here.
- Every night a GitHub Action (`.github/workflows/nightly.yml`) runs `fetch_stats.py`, which saves a snapshot of each player's hiscores (and RuneProfile and the TempleOSRS collection log, when available) and rebuilds `data/history.json`.
- `index.html` is the whole site: the monthly competition, six leaderboards, clan insights and per-player progress. No build step.
- `competition.json` holds the current monthly competition.

Not affiliated with Jagex. Old School RuneScape is a trademark of Jagex Ltd.
