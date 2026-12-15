#!/usr/bin/env python3
"""
Pulse updater for chuma.live
----------------------------
Runs every hour on GitHub Actions. Collects:
  * SA indicators from the SARB web API (policy rate, prime, CPI, PPI, bond yields, official rand rates)
  * Live-ish market prices (rand crosses, commodities, equity indices) from Yahoo Finance, Stooq as backup
  * The most important local + international economic headlines from publisher RSS feeds
  * SARB announcements
  * The latest Below The Headline posts from Substack

Writes everything to pulse.json, which the website reads.

Golden rule: if a source fails, keep the last good value from the previous run (marked stale)
instead of blanking that part of the site.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import math
import re
import sys
from pathlib import Path

import feedparser
import requests

ROOT = Path(__file__).resolve().parent   # files live in the repo root
CONFIG_PATH = ROOT / "pulse.config.json"
OUT_PATH = ROOT / "pulse.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml;q=0.9, application/json;q=0.9, */*;q=0.8",
    "Accept-Language": "en-ZA,en;q=0.9",
}
TIMEOUT = 20
UTC = dt.timezone.utc
SAST = dt.timezone(dt.timedelta(hours=2), "SAST")

SARB_URL = "https://custom.resbank.co.za/SarbWebApi/WebIndicators/HomePageRates"
# SARB timeseries code -> (key, label)
SARB_INDICATORS = {
    "MMRD002A": ("repo", "SARB policy (repo) rate"),
    "MMRD000A": ("prime", "Prime lending rate"),
    "CPI1000F": ("cpi", "CPI inflation (y/y)"),
    "PPI1000F": ("ppi", "PPI inflation (y/y)"),
    "MMRD709A": ("bond10", "10-yr govt bond (R209)"),
    "MMRD855A": ("zaronia", "ZARONIA"),
    "EER5504A": ("neer", "Rand trade-weighted index"),
}

LOG: list[str] = []


def log(msg: str) -> None:
    LOG.append(msg)
    print(msg, file=sys.stderr)


def now_utc() -> dt.datetime:
    return dt.datetime.now(UTC)


# --------------------------------------------------------------------------- helpers
def http_get(url: str, **kw) -> requests.Response:
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r


def rnd(x, n=4):
    return None if x is None else round(float(x), n)


def pct_change(new, old):
    if new is None or old in (None, 0):
        return None
    return round((new - old) / old * 100, 2)


def clean_text(raw: str, limit: int = 230) -> str:
    """Strip HTML and publisher boilerplate, then trim to a short summary at a word boundary."""
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"The post .*? appeared first on .*?\.?$", "", text, flags=re.I)
    text = re.sub(r"\s*(Continue reading|Read more)\.*\s*$", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:-–— ")
    return cut + "…"


def entry_time(entry) -> dt.datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        t = entry.get(attr)
        if t:
            return dt.datetime(*t[:6], tzinfo=UTC)
    return None


def entry_image(entry) -> str | None:
    for m in entry.get("media_content", []) or []:
        if m.get("url"):
            return m["url"]
    for m in entry.get("media_thumbnail", []) or []:
        if m.get("url"):
            return m["url"]
    for enc in entry.get("enclosures", []) or []:
        if str(enc.get("type", "")).startswith("image") and enc.get("href"):
            return enc["href"]
    body = ""
    if entry.get("content"):
        body = entry["content"][0].get("value", "")
    body = body or entry.get("summary", "")
    m = re.search(r'<img[^>]+src="([^"]+)"', body)
    return m.group(1) if m else None


def fetch_feed(url: str):
    resp = http_get(url)
    parsed = feedparser.parse(resp.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"unreadable feed: {parsed.bozo_exception}")
    return parsed


# --------------------------------------------------------------------------- SARB
def fetch_sarb() -> tuple[dict, dict]:
    """Returns (indicators, official_fx) keyed by our keys / SARB codes."""
    data = http_get(SARB_URL).json()
    indicators, fx = {}, {}
    for row in data:
        code = row.get("TimeseriesCode")
        value = row.get("Value")
        if value is None:
            continue
        item = {
            "value": rnd(value, 4),
            "date": (row.get("Date") or "")[:10],
            "direction": row.get("UpDown"),
            "source": "SARB",
        }
        if code in SARB_INDICATORS:
            key, label = SARB_INDICATORS[code]
            unit = "" if key == "neer" else "%"
            indicators[key] = {"key": key, "label": label, "unit": unit, **item}
        elif row.get("SectionId") == "HPREXCH":
            fx[code] = item
    if not indicators:
        raise ValueError("SARB returned no recognised indicators")
    return indicators, fx


# --------------------------------------------------------------------------- markets
# Source chain for every market item (tested from GitHub's runners, Dec 2026):
#   1. Yahoo Finance, ONE batched "spark" request for all symbols (single calls get rate-limited)
#   2. CNBC quote feed, also one batched request (live price + daily % change, no trend line)
#   3. Currency CDN for rand crosses and precious metals (daily)
#   4. US Treasury CSV for the US 10-year yield (daily)
#   5. last good value from the previous run, marked stale
_YAHOO: dict[str, dict] = {}
_CNBC: dict[str, dict] = {}
_CDN_CACHE: list | None = None


def _series_from_chart(res: dict) -> dict | None:
    meta = res.get("meta", {})
    closes = [c for c in (res.get("indicators", {}).get("quote") or [{}])[0].get("close", []) if c is not None]
    price = meta.get("regularMarketPrice") or (closes[-1] if closes else None)
    if price is None:
        return None
    prev = closes[-2] if len(closes) >= 2 else meta.get("chartPreviousClose")
    ts = meta.get("regularMarketTime")
    return {"value": rnd(price, 4), "change_pct": pct_change(price, prev),
            "spark": [rnd(c, 4) for c in closes[-22:]],
            "as_of": dt.datetime.fromtimestamp(ts, UTC).isoformat() if ts else None,
            "source": "Yahoo Finance"}


def prefetch_yahoo(symbols: list[str]) -> None:
    for i in range(0, len(symbols), 10):
        chunk = symbols[i:i + 10]
        try:
            js = http_get("https://query1.finance.yahoo.com/v7/finance/spark",
                          params={"symbols": ",".join(chunk), "range": "1mo", "interval": "1d"}).json()
            for item in js.get("spark", {}).get("result", []) or []:
                resp = (item.get("response") or [None])[0]
                q = _series_from_chart(resp) if resp else None
                if q:
                    _YAHOO[item["symbol"]] = q
        except Exception as e:  # noqa: BLE001
            log(f"[market] Yahoo batch {chunk}: {e}")


def _num(x):
    try:
        return float(str(x).replace(",", "").replace("%", "").replace("+", ""))
    except (TypeError, ValueError):
        return None


def prefetch_cnbc(symbols: list[str]) -> None:
    if not symbols:
        return
    try:
        js = http_get("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol",
                      params={"symbols": "|".join(symbols), "requestMethod": "itv", "noform": 1,
                              "partnerId": 2, "fund": 1, "exthrs": 1, "output": "json"}).json()
        quotes = js.get("FormattedQuoteResult", {}).get("FormattedQuote", [])
        if isinstance(quotes, dict):
            quotes = [quotes]
        for q in quotes:
            last = _num(q.get("last"))
            if last is None:
                continue
            _CNBC[q.get("symbol")] = {"value": rnd(last, 4), "change_pct": _num(q.get("change_pct")),
                                      "spark": [], "as_of": q.get("last_time"), "source": "CNBC"}
    except Exception as e:  # noqa: BLE001
        log(f"[market] CNBC batch: {e}")


def _cdn_day(day: str) -> dict:
    urls = [f"https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@{day}/v1/currencies/usd.min.json",
            f"https://{day}.currency-api.pages.dev/v1/currencies/usd.min.json"]
    last = None
    for u in urls:
        try:
            return http_get(u).json()
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(f"currency CDN {day}: {last}")


def cdn_series() -> list:
    """[(date, {code: units per USD}), ...] oldest -> newest, ~3 weeks of history."""
    global _CDN_CACHE
    if _CDN_CACHE is None:
        latest = _cdn_day("latest")
        series = {latest["date"]: latest["usd"]}
        end = dt.date.fromisoformat(latest["date"])
        for back in range(1, 22, 2):
            day = (end - dt.timedelta(days=back)).isoformat()
            try:
                series[day] = _cdn_day(day)["usd"]
            except Exception:  # noqa: BLE001
                pass
        _CDN_CACHE = sorted(series.items())
    return _CDN_CACHE


def fetch_cdn(code: str, kind: str) -> dict:
    """kind 'zar_cross': rand per 1 unit of `code`; 'usd_price': USD price of 1 unit (metals)."""
    def value(rates):
        if kind == "zar_cross":
            return rates["zar"] if code == "usd" else rates["zar"] / rates[code]
        return 1 / rates[code]
    series = [(d, value(r)) for d, r in cdn_series() if code == "usd" or code in r]
    if not series:
        raise RuntimeError(f"currency CDN has no {code}")
    vals = [v for _, v in series]
    return {"value": rnd(vals[-1], 4), "change_pct": pct_change(vals[-1], vals[-2]) if len(vals) > 1 else None,
            "spark": [rnd(v, 4) for v in vals], "as_of": series[-1][0], "source": "Currency API (daily)"}


def fetch_treasury(column: str) -> dict:
    year = dt.date.today().year
    url = (f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
           f"{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")
    lines = http_get(url).text.strip().splitlines()
    head = [h.strip('"') for h in lines[0].split(",")]
    idx = head.index(column)
    rows = []
    for line in lines[1:]:
        cells = line.split(",")
        v = _num(cells[idx]) if idx < len(cells) else None
        if v is not None:
            m, d, y = cells[0].split("/")
            rows.append((f"{y}-{m}-{d}", v))
    rows.sort()
    vals = [v for _, v in rows]
    return {"value": vals[-1], "change_pct": None, "spark": vals[-22:], "as_of": rows[-1][0],
            "source": "US Treasury"}


def fetch_market(spec: dict) -> dict:
    symbols = spec.get("yahoo") or []
    if isinstance(symbols, str):
        symbols = [symbols]
    for sym in symbols:
        if sym in _YAHOO:
            return _YAHOO[sym]
    if spec.get("cnbc") in _CNBC:
        return _CNBC[spec["cnbc"]]
    errors = [f"Yahoo/CNBC had no data for {spec['key']}"]
    if spec.get("cdn"):
        try:
            return fetch_cdn(spec["cdn"], spec.get("cdn_kind", "zar_cross"))
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
    if spec.get("treasury"):
        try:
            return fetch_treasury(spec["treasury"])
        except Exception as e:  # noqa: BLE001
            errors.append(f"Treasury: {e}")
    raise RuntimeError("; ".join(errors))


# --------------------------------------------------------------------------- news
def score_item(title: str, summary: str, kw: dict) -> float:
    text = f" {title} {title} {summary} ".lower()  # title counts double
    if any(x in text for x in kw["exclude"]):
        return -1
    s = 0.0
    for word in kw["high"]:
        if word in text:
            s += 3
    for word in kw["medium"]:
        if word in text:
            s += 2
    for word in kw["low"]:
        if re.search(rf"\b{re.escape(word)}\b", text):
            s += 1
    return s


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", t.lower())[:70]


def fetch_news(cfg: dict, kw: dict, previous_links: set[str], status: dict) -> dict:
    now = now_utc()
    max_age = cfg.get("max_age_hours", 72)
    pool = {"local": [], "international": []}

    for feed in cfg["feeds"]:
        name = feed["source"]
        try:
            parsed = fetch_feed(feed["url"])
        except Exception as e:  # noqa: BLE001
            status[f"news:{name}"] = f"error: {e}"
            log(f"[news] {name} failed: {e}")
            continue
        status[f"news:{name}"] = "ok"
        for entry in parsed.entries[:40]:
            title = clean_text(entry.get("title", ""), 200)
            link = entry.get("link")
            if not title or not link:
                continue
            published = entry_time(entry) or now
            age_h = max((now - published).total_seconds() / 3600, 0)
            if age_h > max_age:
                continue
            summary = clean_text(entry.get("summary", ""))
            raw = score_item(title, summary, kw)
            min_score = 2 if feed.get("business_only") else 3
            if raw < min_score:
                continue
            # importance = relevance x source weight, decaying with age (half-life ~12h)
            importance = raw * feed.get("weight", 1.0) * math.exp(-age_h / 17)
            pool[feed["region"]].append({
                "title": title,
                "summary": summary,
                "link": link,
                "source": name,
                "published": published.isoformat(),
                "score": round(importance, 3),
                "hot": raw >= 7 and age_h <= 3,
                "new": link not in previous_links,
            })

    out = {}
    for region, items in pool.items():
        items.sort(key=lambda x: x["score"], reverse=True)
        chosen, seen, per_source = [], set(), {}
        limit = cfg.get(f"max_{region}", 6)
        for it in items:
            key = norm_title(it["title"])
            if key in seen or per_source.get(it["source"], 0) >= cfg.get("max_per_source", 3):
                continue
            seen.add(key)
            per_source[it["source"]] = per_source.get(it["source"], 0) + 1
            chosen.append(it)
            if len(chosen) >= limit:
                break
        out[region] = chosen
    return out


def fetch_sarb_news(url: str) -> list:
    wanted = re.compile(r"monetary policy|mpc|statement|quarterly bulletin|review|speech|address|"
                        r"inflation|financial stability|governor", re.I)
    junk = re.compile(r"notes to tables|assignment|tables|errata|corrigend|descriptions|time series|assets and liabilities", re.I)
    parsed = fetch_feed(url)
    items, seen = [], set()
    for e in parsed.entries:
        title = clean_text(e.get("title", ""), 160)
        if not title or not wanted.search(title) or junk.search(title):
            continue
        link = e.get("link") or ""
        if link.startswith("/"):
            link = "https://www.resbank.co.za" + link
        if title in seen:
            continue
        seen.add(title)
        t = entry_time(e)
        items.append({"title": title, "link": link, "published": t.isoformat() if t else None})
        if len(items) >= 4:
            break
    return items


def fetch_substack(url: str) -> list:
    parsed = fetch_feed(url)
    posts = []
    for e in parsed.entries[:6]:
        t = entry_time(e)
        posts.append({
            "title": clean_text(e.get("title", ""), 160),
            "subtitle": clean_text(e.get("summary", ""), 200),
            "link": e.get("link"),
            "published": t.isoformat() if t else None,
            "image": entry_image(e),
        })
    return posts


# --------------------------------------------------------------------------- "this hour" highlights
def build_highlights(new: dict, old: dict) -> list[str]:
    notes = []
    old_ind = (old or {}).get("indicators", {})
    for key, label in (("repo", "SARB policy rate"), ("cpi", "CPI inflation"), ("prime", "Prime rate")):
        n, o = new["indicators"].get(key), old_ind.get(key)
        if n and o and n.get("value") is not None and o.get("value") is not None and n["value"] != o["value"]:
            verb = "up" if n["value"] > o["value"] else "down"
            notes.append(f"{label} {verb}: {o['value']:.2f}% → {n['value']:.2f}%")
    movers = []
    for group in ("fx", "commodities", "equities"):
        for m in new["markets"].get(group, []):
            if m.get("change_pct") is not None and not m.get("stale"):
                movers.append(m)
    movers.sort(key=lambda m: abs(m["change_pct"]), reverse=True)
    for m in movers[:4]:
        if abs(m["change_pct"]) < 0.5:
            break
        if m["key"].endswith("zar"):
            # USD/ZAR rising = rand weakening
            word = "weaker" if m["change_pct"] > 0 else "stronger"
            notes.append(f"Rand {word} vs {m['label'][:3]} ({abs(m['change_pct']):.1f}%)")
        else:
            word = "up" if m["change_pct"] > 0 else "down"
            notes.append(f"{m['label']} {word} {abs(m['change_pct']):.1f}%")
    hot = [n for r in ("local", "international") for n in new["news"].get(r, []) if n.get("hot")]
    for n in hot[:2]:
        notes.append(f"Breaking: {n['title']}")
    return notes


# --------------------------------------------------------------------------- main
def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    old = {}
    if OUT_PATH.exists():
        try:
            old = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log("previous pulse.json unreadable; starting fresh")

    status: dict[str, str] = {}
    out = {
        "updated_at": now_utc().isoformat(timespec="seconds"),
        "indicators": {},
        "quarterly": cfg.get("quarterly", []),
        "markets": {"fx": [], "commodities": [], "equities": []},
        "news": {"local": [], "international": []},
        "sarb_news": [],
        "writing": [],
    }

    # SARB indicators + official FX
    sarb_fx = {}
    try:
        out["indicators"], sarb_fx = fetch_sarb()
        status["sarb"] = "ok"
    except Exception as e:  # noqa: BLE001
        status["sarb"] = f"error: {e}"
        log(f"[sarb] {e}")
        out["indicators"] = {k: {**v, "stale": True} for k, v in old.get("indicators", {}).items()}

    ind = out["indicators"]
    if ind.get("repo") and ind.get("cpi"):
        ind["real_repo"] = {
            "key": "real_repo", "label": "Real repo rate (repo − CPI)", "unit": "%",
            "value": round(ind["repo"]["value"] - ind["cpi"]["value"], 2),
            "date": ind["cpi"]["date"], "source": "Calculated", "direction": None,
            "stale": bool(ind["repo"].get("stale") or ind["cpi"].get("stale")),
        }

    # Markets: batch the quote requests first
    specs = [sp for g in ("fx", "commodities", "equities") for sp in cfg.get(g, [])]
    ysyms = []
    for sp in specs:
        ys = sp.get("yahoo") or []
        ysyms += [ys] if isinstance(ys, str) else ys
    prefetch_yahoo(ysyms)
    prefetch_cnbc([sp["cnbc"] for sp in specs if sp.get("cnbc") and not any(
        y in _YAHOO for y in ([sp["yahoo"]] if isinstance(sp.get("yahoo"), str) else sp.get("yahoo") or []))])
    old_markets = {m["key"]: m for g in old.get("markets", {}).values() for m in g}
    for group in ("fx", "commodities", "equities"):
        for spec in cfg.get(group, []):
            base = {"key": spec["key"], "label": spec["label"], "unit": spec.get("unit", "")}
            try:
                q = fetch_market(spec)
                status[f"mkt:{spec['key']}"] = "ok"
                item = {**base, **q}
            except Exception as e:  # noqa: BLE001
                status[f"mkt:{spec['key']}"] = f"error: {e}"
                log(f"[market] {spec['key']}: {e}")
                official = sarb_fx.get(spec.get("sarb", ""))
                if official:  # SARB official daily rate as backup for rand crosses
                    item = {**base, "value": official["value"], "change_pct": None, "spark": [],
                            "as_of": official["date"], "source": "SARB (official daily)"}
                elif spec["key"] in old_markets:
                    item = {**old_markets[spec["key"]], "stale": True}
                else:
                    continue
            if group == "fx" and spec.get("sarb") in sarb_fx:
                item["official"] = sarb_fx[spec["sarb"]]["value"]
            out["markets"][group].append(item)

    # News
    prev_links = {n["link"] for r in old.get("news", {}).values() for n in r}
    try:
        out["news"] = fetch_news(cfg["news"], cfg["keywords"], prev_links, status)
    except Exception as e:  # noqa: BLE001
        log(f"[news] {e}")
    for region in ("local", "international"):
        if not out["news"].get(region) and old.get("news", {}).get(region):
            out["news"][region] = [{**n, "new": False} for n in old["news"][region]]

    # SARB announcements
    if cfg.get("sarb_news_feed"):
        try:
            out["sarb_news"] = fetch_sarb_news(cfg["sarb_news_feed"])
            status["sarb_news"] = "ok"
        except Exception as e:  # noqa: BLE001
            status["sarb_news"] = f"error: {e}"
            out["sarb_news"] = old.get("sarb_news", [])

    # Below The Headline
    if cfg.get("substack_feed"):
        try:
            out["writing"] = fetch_substack(cfg["substack_feed"])
            status["substack"] = "ok"
        except Exception as e:  # noqa: BLE001
            status["substack"] = f"error: {e}"
            log(f"[substack] {e}")
            out["writing"] = old.get("writing", [])
    else:
        out["writing"] = old.get("writing", [])
        status["substack"] = "not configured"

    out["highlights"] = build_highlights(out, old)
    out["status"] = status

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(1 for v in status.values() if v == "ok")
    log(f"Pulse written: {ok}/{len(status)} sources ok")
    # Never fail the workflow because one source was down; fail only if everything failed.
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
