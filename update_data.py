"""Global Markets Monitor: fetches public market data and writes data.json.

Standard library only. Run:  python3 update_data.py
Instruments come from watchlist.json, so add or remove tickers there, not here.
If a source fails, the last good history is kept and the page shows its older date.
"""
import csv, datetime as dt, io, json, os, re, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
YEARS = 2          # years of daily history kept
UST = {"US3M": "3 Mo", "US2Y": "2 Yr", "US5Y": "5 Yr", "US10Y": "10 Yr", "US30Y": "30 Yr"}
TODAY = dt.datetime.now(dt.timezone.utc).date()
START = (TODAY - dt.timedelta(days=366 * YEARS)).isoformat()

# Publications to leave out of the headlines (no subscription)
BLOCKED = ("wsj", "wall street journal", "financial times", "ft.com")
NEWS = {
    "Central banks": '(Fed OR FOMC OR ECB OR BOJ OR PBOC OR "Bank of England") (rate OR meeting OR hike OR cut)',
    "Macro": "(CPI OR PCE OR inflation OR GDP OR payrolls OR PMI) economy",
    "Policy": "(tariff OR Treasury OR Politburo OR stimulus) (economy OR trade OR markets)",
    "Companies": "(Nvidia OR Microsoft OR Amazon OR Alphabet OR Meta OR TSMC OR Broadcom) (earnings OR guidance OR capex)",
    "Geopolitics and commodities": "(oil OR OPEC OR gold OR Iran OR Russia) (markets OR prices)",
}
CCY = {"USD", "EUR", "GBP", "JPY", "CNY"}


def get(url, tries=3, timeout=20):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


# --- sources: each returns {date: (level, total-return level)} ---------------
def yahoo(sym):
    d = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range={YEARS}y&interval=1d"))
    r = d["chart"]["result"][0]
    close = r["indicators"]["quote"][0]["close"]
    adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose") or close
    tz = dt.timezone(dt.timedelta(seconds=r["meta"].get("gmtoffset") or 0))
    day = lambda t: dt.datetime.fromtimestamp(t, tz).date().isoformat()
    out = {day(t): (c, a if a is not None else c) for t, c, a in zip(r["timestamp"], close, adj) if c is not None}
    px, t = r["meta"].get("regularMarketPrice"), r["meta"].get("regularMarketTime")
    if px and t and (not out or day(t) >= max(out)):
        out[day(t)] = (px, px)
    return out


def treasury():
    out = {s: {} for s in UST}
    for y in range(TODAY.year - YEARS, TODAY.year + 1):
        txt = get("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                  f"{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
        for row in csv.DictReader(io.StringIO(txt)):
            d = dt.datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()
            for s, col in UST.items():
                if row.get(col):
                    out[s][d] = (float(row[col]),) * 2
    return out


def bundesbank(_):
    txt = get("https://api.statistiken.bundesbank.de/rest/data/BBSSY/D.REN.EUR.A630.000000WT1010.A?format=sdmx_csv&lastNObservations=560")
    out = {}
    for ln in txt.splitlines()[1:]:
        c = ln.split(";")
        try:
            out[c[7].strip()] = (float(c[8].replace(",", ".")),) * 2
        except (IndexError, ValueError):
            pass
    return out


def nyfed(_):
    d = json.loads(get("https://markets.newyorkfed.org/api/rates/secured/sofr/last/520.json"))
    return {x["effectiveDate"]: (float(x["percentRate"]),) * 2 for x in d["refRates"] if x.get("percentRate") is not None}


def fred(sid):
    key, scale = os.environ.get("FRED_API_KEY", "").strip(), 1 if sid == "T10YIE" else 100   # spreads to bp
    if key:
        d = json.loads(get(f"https://api.stlouisfed.org/fred/series/observations?series_id={sid}&api_key={key}&file_type=json&observation_start={START}"))
        rows = [(o["date"], o["value"]) for o in d["observations"]]
    else:
        rows = [r[:2] for r in csv.reader(io.StringIO(get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={START}"))) if len(r) > 1][1:]
    return {d: (round(float(v) * scale, 2),) * 2 for d, v in rows if v not in (".", "")}


# --- news and calendar -------------------------------------------------------
def blocked(source, url):
    s = f"{source} {urllib.parse.urlparse(url).netloc}".lower()
    return any(b in s for b in BLOCKED)


def headlines():
    out, seen = [], set()
    for bucket, q in NEWS.items():
        try:
            root = ET.fromstring(get("https://news.google.com/rss/search?hl=en-GB&gl=GB&ceid=GB:en&q=" + urllib.parse.quote(q + " when:3d")))
        except Exception as e:
            print("news failed:", bucket, type(e).__name__)
            continue
        n = 0
        for it in root.iter("item"):
            src, url = it.findtext("source") or "", it.findtext("link") or ""
            title = re.sub(r"\s+-\s+" + re.escape(src) + r"$", "", it.findtext("title") or "")
            k = re.sub(r"\W+", "", title.lower())[:45]
            if not title or k in seen or blocked(src, url) or not url.startswith("https://"):
                continue
            try:
                when = parsedate_to_datetime(it.findtext("pubDate"))
            except Exception:
                continue
            seen.add(k)
            out.append({"title": title, "source": src, "date": f"{when:%b} {when.day}", "url": url, "bucket": bucket})
            n += 1
            if n == 3:
                break
    return out


def calendar():
    out = []
    for e in json.loads(get("https://nfs.faireconomy.media/ff_calendar_thisweek.json")):
        if e.get("country") in CCY and e.get("impact") in ("High", "Medium") and e["date"][:10] >= TODAY.isoformat():
            parts = [f"{a} {e[b]}" for a, b in (("Forecast", "forecast"), ("Previous", "previous")) if e.get(b)]
            out.append({"date": e["date"], "ccy": e["country"], "title": e["title"], "detail": " · ".join(parts), "high": e["impact"] == "High"})
    return sorted(out, key=lambda x: x["date"])[:14]


# --- output ------------------------------------------------------------------
def sig(x):
    return float(f"{x:.6g}")


def write(series, news, events, built, failed):
    """One shared list of weekdays; each instrument holds one value per weekday (null = no print)."""
    last = max(max(s) for s in series.values() if s)
    d, days = dt.date.fromisoformat(START), []
    while d.isoformat() <= last:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += dt.timedelta(days=1)
    items = []
    for group, rows in json.load(open(os.path.join(HERE, "watchlist.json"))).items():
        for w in rows:
            s = series.get(w["symbol"]) or {}
            it = {**w, "group": group, "failed": w["symbol"] in failed,
                  "level": [sig(s[x][0]) if x in s else None for x in days]}
            if w["kind"] == "etf":      # total-return series for performance
                it["tr"] = [sig(s[x][1]) if x in s else None for x in days]
            items.append(it)
    j = lambda o: json.dumps(o, separators=(",", ":"), ensure_ascii=False)
    with open(os.path.join(HERE, "data.json"), "w", encoding="utf-8") as f:
        f.write('{"built":' + j(built) + ',\n"days":' + j(days) + ',\n"news":' + j(news) + ',\n"events":' + j(events)
                + ',\n"items":[\n' + ",\n".join(j(i) for i in items) + "\n]}\n")


def main():
    path, old = os.path.join(HERE, "data.json"), {}
    if os.path.exists(path):
        old = json.load(open(path, encoding="utf-8"))
    series = {}
    for it in old.get("items", []):
        tr = it.get("tr") or it["level"]
        series[it["symbol"]] = {d: (a, b) for d, a, b in zip(old["days"], it["level"], tr) if a is not None}

    watch = [w for g in json.load(open(os.path.join(HERE, "watchlist.json"))).values() for w in g]
    failed = set()
    try:
        ust = treasury()
    except Exception as e:
        ust = {}
        print("treasury failed:", type(e).__name__)
    fetchers = {"yahoo": yahoo, "fred": fred, "nyfed": nyfed, "bbk": bundesbank, "ust": lambda s: ust[s]}

    def one(w):
        try:
            s = fetchers[w["source"]](w["symbol"])
            return w["symbol"], s if len(s) >= 2 else None
        except Exception as e:
            print("failed:", w["symbol"], type(e).__name__)
            return w["symbol"], None

    with ThreadPoolExecutor(6) as ex:
        for sym, s in ex.map(one, watch):
            if s:
                series[sym] = s
            else:
                failed.add(sym)
    if len(failed) > len(watch) * 0.5:
        raise SystemExit(f"{len(failed)} of {len(watch)} instruments failed; keeping the previous data.json")
    news = headlines() or old.get("news", [])
    try:
        events = calendar()
    except Exception as e:
        print("calendar failed:", type(e).__name__)
        events = [e for e in old.get("events", []) if e["date"][:10] >= TODAY.isoformat()]
    write(series, news, events, dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), failed)
    print(f"{len(watch) - len(failed)} of {len(watch)} instruments updated")


if __name__ == "__main__":
    main()
