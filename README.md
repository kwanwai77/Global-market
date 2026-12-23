# Global markets monitor

A free page that refreshes itself every hour on weekdays. No server and no subscription.

## Set up (about 10 minutes, once)

1. On github.com choose **New repository**. Name it, for example, `markets`, set it to **Public** and create it.
2. Choose **uploading an existing file**, then drag in everything from this folder, including the `.github` folder. Commit.
   On a Mac, press **Cmd + Shift + .** in Finder first, because `.github` is hidden.
3. Open the **Actions** tab. The run **Refresh market data** starts by itself. Wait for the green tick.
   If it is not listed, `.github/workflows/refresh.yml` was not uploaded.
4. Open **Settings > Pages**. Under **Branch** choose **gh-pages** and **/ (root)**, then **Save**.
5. After a minute or two the page is live at `https://YOUR-USERNAME.github.io/markets/`.

On an iPhone, open that address in Safari and choose **Share > Add to Home Screen**.

**If credit spreads stop updating:** get a free key from fred.stlouisfed.org (My Account > API Keys). In the repository
open **Settings > Secrets and variables > Actions**, add a secret named `FRED_API_KEY` and paste the key there. Never put it in a file.

## Change what it tracks

Edit `watchlist.json` on GitHub and commit. The page refreshes by itself. To add a share, copy a line in **My watchlist**
and change the ticker and name. Tickers are Yahoo Finance's: `0700.HK`, `SHEL.L`, `ASML.AS`, `TSM`.

The symbols used by the summary panels (S&P 500, sector ETFs and so on) should stay in the file.

## Keep in mind

- The page and the repository are public. Do not add holdings, position sizes, manager names or internal notes.
- Yahoo Finance is an unofficial feed that can be delayed or fail. When a source fails, the last good value stays
  with its own date, and the header counts what was not updated.
- GitHub can start hourly runs late.
