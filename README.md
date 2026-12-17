# Flight tracker

Checks flight prices twice a day and writes them to `prices.json`.

## Setup

1. Create a **public** GitHub repo and push these files, including the hidden `.github` folder.
2. Sign up at serpapi.com on the free plan and copy your API key.
3. In the repo, go to Settings > Secrets and variables > Actions and add a secret named `SERPAPI_KEY`.
4. Go to Actions > Track flight prices > Run workflow.
5. Check that `prices.json` appears in the repo.

Never put the API key in a file. The repo is public, so your routes and dates are too.

## Usage

Each price check uses 3 searches: the round trip plus each one-way. Twice a day is about 186 a month, against 250 on the free plan.

The workflow starts up to 6 times a day, because GitHub sometimes drops scheduled runs. Prices are checked at most twice a day: once before noon and once after, Central time. The other runs stop without using a search, and so does a manual run in a half day that already had its check.

The script skips a check when searches are nearly used up, and stops after the trip date.

If a search comes back empty, the last good price stays. `price_at` says when it was found, `misses` counts the empty checks since, and the run log gives the reason.

Change routes, dates and limits in `config.json`. Change the schedule in `.github/workflows/track.yml`.
