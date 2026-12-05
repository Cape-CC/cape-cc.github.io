# Cape CC leaderboards

A fan-made progress tracker and leaderboard site for the Old School RuneScape clan **Cape CC**.
It is hosted on GitHub Pages and updated every night by a GitHub Action. Not affiliated with Jagex.

## How it works
- `players.json` lists the clan members and their account type (`main`, `ironman`, `hardcore`, `ultimate`). Add or remove players here.
- `fetch_stats.py` runs every night (workflow `.github/workflows/nightly.yml`, 02:00 UTC). For each player it saves a snapshot of the official hiscores
  (normal or ironman hiscores, depending on the type) and of RuneProfile (`api.runeprofile.com/v1/accounts/<name>`, an unofficial community API) in `data/snapshots/`.
  It then rebuilds `data/history.json`, which the page reads. Old snapshots without a player name in the file name belong to `iron poedie`.
- `index.html` is the whole site: six leaderboards, a weekly competition and a per-player progress chart. Plain HTML/JS, Chart.js from a CDN, no build step.
- `competition.json` holds the current weekly competition (`name`, `metric`, `start`, `end`). Metrics: `xp`, `skill:<Skill>`, `activity:<Name>`, `raids`, `bosses`, `clogs`, `level`.

## The six leaderboards
Queen of Raids (raid completions, with a breakdown per raid), King of Clogs (collection log slots), Princess of XP (xp, breakdown per skill),
Prince of Levels (total level), Boss of Bosses (boss kills, raids included, breakdown per boss), Baby of CA's (combat achievements, from RuneProfile only).
Each can show gains over 24 hours, 7 days or 30 days, or the all-time total.

## Choices made so far
- The page is in English. The owner chats in Dutch.
- Combat achievements and quests are not in the hiscores, so they only exist for players who use the RuneProfile RuneLite plugin.
- Raids and bosses are recognised by name patterns in `index.html` (`RAID_RE`, `NOT_BOSS_RE`). If a boss is missing or wrong, adjust those.
- Wise Old Man was considered for history and competitions but the owner does not want it for now.
- The current look is an OSRS-style dark brown theme. The owner wants a very modern look and is comparing three directions
  (A Daylight, B Midnight, C Arena) on a design canvas; the choice is still open.
- The site address contains the owner's GitHub username. Moving the repo to a GitHub organisation (for example `capecc`) was suggested; undecided.

## Ideas not built yet
Milestones with dates ("99 reached"), goals per player, a weekly summary, more hiscores data (clues).

## Working notes
- Never reproduce game assets or the official logo. Keep the fan-project disclaimer in the footer.
- Be gentle with the hiscores: one request per player per night, with a short pause between requests.
