# Cape CC leaderboards

A fan-made progress tracker and leaderboard site for the Old School RuneScape clan **Cape CC**.
It is hosted on GitHub Pages and updated every night by a GitHub Action. Not affiliated with Jagex.

## How it works
- `players.json` lists the clan members and their account type (`main`, `ironman`, `hardcore`, `ultimate`). Add or remove players here.
- `fetch_stats.py` runs every night (workflow `.github/workflows/nightly.yml`, 02:00 UTC). For each player it saves a snapshot of the official hiscores
  (normal or ironman hiscores, depending on the type) and of RuneProfile (`api.runeprofile.com/v1/accounts/<name>`, an unofficial community API) in `data/snapshots/`.
  It also asks TempleOSRS (`templeosrs.com/api/collection-log/...`) for each player's collection log items. That only works for players who synced their log
  with the TempleOSRS RuneLite plugin; others are skipped, and a Temple failure never fails the run. A `<date>-<player>-temple.json` snapshot is only saved when the log changed.
  It then rebuilds `data/history.json`, which the page reads. `history.json` has `clogs` (per player slug: `total`, `of`, `checked`, `changed`,
  `items` as item id -> [count, date, category], `recent` drops with a `notable` flag) and `clogNames` (item id -> name). Items from a player's first sync all carry that sync date;
  only `recent` has real drop dates. Old snapshots without a player name in the file name belong to `iron poedie`.
- `index.html` is the whole site: a hero with the monthly competition and its podium (top 3), six leaderboards, Clan insights (rivalry watch, milestone radar, clan pulse) and a per-player progress chart. Plain HTML/JS, Chart.js from a CDN, no build step. The hero image is `assets/hydra-banner.jpg`, supplied by the owner.
- `competition.json` holds the current competition, one per calendar month (`name`, `metric`, `month` as `YYYY-MM`; old `start`/`end` files still work). Metrics: `xp`, `skill:<Skill>`, `activity:<Name>`, `raids`, `bosses`, `clogs`, `level`.

## The six leaderboards
Queen of Raids (raid completions, with a breakdown per raid), King of Clogs (collection log slots), Princess of XP (xp, breakdown per skill),
Prince of Levels (total level), Boss of Bosses (boss kills, raids included, breakdown per boss), Baby of CA's (combat achievements, from RuneProfile only).
Each can show gains over 24 hours, 7 days or 30 days, or the all-time total.

## Choices made so far
- The page is in English. The owner chats in Dutch.
- Combat achievements and quests are not in the hiscores, so they only exist for players who use the RuneProfile RuneLite plugin.
- Raids and bosses are recognised by name patterns in `index.html` (`RAID_RE`, `NOT_BOSS_RE`). If a boss is missing or wrong, adjust those.
- Wise Old Man was considered for history and competitions but the owner does not want it for now.
- Look: the owner chose option 1 "Abyss" (December 2026): dark petrol, lime buttons, Space Grotesk + Inter, the hydra image as a full-width hero.
- Competitions run per calendar month, with the top 3 shown as a podium at the top of the page.
- The site address contains the owner's GitHub username. Moving the repo to a GitHub organisation (for example `capecc`) was suggested; undecided.

## Ideas not built yet
Goals per player, a weekly summary, more hiscores data (clues).

## Working notes
- Never add game assets or the official logo on our own initiative (the hydra banner was supplied by the owner). Keep the fan-project disclaimer in the footer.
- Be gentle with the hiscores: one request per player per night, with a short pause between requests.
