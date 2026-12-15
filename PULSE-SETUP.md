# The Pulse: live data for chuma.live

This section updates itself every hour. A GitHub Action collects fresh data and saves it to `data/pulse.json`, then GitHub Pages republishes the site. You don't need to do anything after setup.

## What's in this folder

| File | What it does |
|---|---|
| `scripts/update_pulse.py` | Collects the data (SARB, Stats SA, markets, news, Substack) |
| `scripts/requirements.txt` | The two Python libraries the script needs |
| `.github/workflows/pulse.yml` | Runs the script every hour at :07 |
| `pulse.config.json` | **Your control panel**: sources, keywords, Substack link, quarterly figures |
| `data/pulse.json` | The live data file. It starts with real SARB values from 15 Dec 2026 |
| `assets/pulse/pulse.css` / `pulse.js` | The section's look and behaviour |
| `pulse-section.html` | The HTML to paste into your `index.html` |

## Setup (about 10 minutes)

1. **Copy** everything except `preview.html` and this file into the root of your chuma.live repo. Keep the folder structure as it is.
2. **Add it to `index.html`:**
   - In `<head>`, add: `<link rel="stylesheet" href="assets/pulse/pulse.css">`
   - Paste the `<section id="pulse">…</section>` from `pulse-section.html` where you want it. After Research and before Writing works well.
   - Before `</body>`, add: `<script src="assets/pulse/pulse.js" defer></script>`
   - In your nav, add: `<a href="#pulse">Pulse</a>`
   - In the section, the "All writing →" link points to `#writing`. Change it if your Writing section uses a different id.
3. **Add your Substack link.** In `pulse.config.json`, set
   `"substack_feed": "https://YOURNAME.substack.com/feed"`
4. **Allow the bot to save:** go to GitHub repo → **Settings → Actions → General → Workflow permissions**, choose **Read and write permissions** and save.
5. **Commit and push**, then open the **Actions** tab → **Update Pulse (hourly)** → **Run workflow**. In about a minute you'll see a "Pulse update" commit, and the live data appears on your site after Pages redeploys.

> If your Pages site is deployed by its own Actions workflow, rather than from a branch, add `workflow_run` on "Update Pulse (hourly)" to that workflow so it redeploys after each update.

## Keeping it right

- **GDP and unemployment** are quarterly and have no clean free API, so they live in the `quarterly` block of `pulse.config.json`. Update the numbers after each Stats SA release (GDP and QLFS each come out roughly four times a year), or ask Claude to do it.
- **News ranking:** headlines score higher for economic keywords (repo, inflation, rand, Fed, tariffs…), adjusted by source and how recent they are. To change what counts as important, edit the `keywords` lists. Anything in `exclude` (sport, celebrities…) is never shown.
- **If a source is down,** the site keeps the last good value and marks it "delayed". Nothing goes blank.
- **Check health:** the `status` field at the bottom of `data/pulse.json` shows which sources worked on the last run.

## Sources

- **SARB web API:** repo, prime, CPI, PPI, R209 bond yield, ZARONIA, official rand rates
- **Yahoo Finance** (Stooq as backup for metals): live rand crosses, gold, platinum, palladium, Brent, copper, coal, JSE, S&P 500, EM, dollar index, US 10-year
- **Publisher RSS feeds:** Moneyweb, BusinessTech, Daily Maverick, BBC Business, The Guardian, Al Jazeera, plus SARB announcements
- **Your Substack RSS feed**

Only headlines and the publisher's own short summary are shown, and each one links to the full article. Nothing is copied from the article body.
