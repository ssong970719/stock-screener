"""1) 종목 목록·주가·재무·배당을 무료 자료에서 모아 data/raw.json.gz 에 저장한다.
- 한국: 네이버 증권 시가총액 순위(코스피+코스닥 보통주) 상위 kr_top_n
- 미국: 나스닥 공식 종목 검색(api.nasdaq.com) 시가총액 상위 us_top_n
- 주가: Yahoo Finance 일괄 받기(최근 760거래일 일봉 OHLCV + 6년 월말 종가)
- 재무·배당: Yahoo Finance. data/fund_cache.json 에 저장해 두고, refresh_days 보다 오래된 것만
  한 번에 최대 max_per_run 개씩 새로 받는다(분기 자료라 매주 전부 받을 필요 없음).
사용법: python collect.py [--limit N] [--fund-max M]
"""
import json, sys, time, gzip, re, datetime as dt
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests, pandas as pd, yfinance as yf

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "methods.json").read_text(encoding="utf-8"))
UNI = CFG["universe"]
DATA = ROOT / "data"; DATA.mkdir(exist_ok=True)
OUT = DATA / "raw.json.gz"
CACHE = DATA / "fund_cache.json"
US_UNI = DATA / "us_universe.json"   # 직전에 받은 미국 종목 명단(나스닥 서버 장애 때 대신 씀)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}
arg = lambda k, d=None: (sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d)
LIMIT = int(arg("--limit", 0)) or None
FUND_MAX = int(arg("--fund-max", UNI.get("fund_max_per_run", 1500)))
KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)
INDEXES = ["069500.KS", "^GSPC"]


def num(s):
    try: return float(str(s).replace(",", "").replace("$", ""))
    except Exception: return 0.0


def kr_universe(n):
    out = []
    for mkt, suf in (("KOSPI", ".KS"), ("KOSDAQ", ".KQ")):
        page = 1
        while True:
            d = requests.get(f"https://m.stock.naver.com/api/stocks/marketValue/{mkt}?page={page}&pageSize=100", headers=UA, timeout=20).json()
            st = d.get("stocks") or []
            for s in st:
                nm, cd = s["stockName"], s["itemCode"]
                if s.get("stockEndType") != "stock" or not cd.endswith("0") or nm.endswith(("우", "우B", "우C")) or "리츠" in nm or "스팩" in nm:
                    continue
                out.append({"ticker": cd + suf, "code": cd, "name": nm, "market": "KR", "exchange": mkt, "cap_hint": num(s.get("marketValue")) * 1e8})
            if len(st) < 100 or page * 100 >= d.get("totalCount", 0): break
            page += 1
            time.sleep(0.1)
    out.sort(key=lambda x: -x["cap_hint"])
    return out[:n]


US_BAD = ("warrant", " unit", " right", "preferred", "depositary", "depository", "notes due", "% ", " fund", "income trust",
          "municipal", "closed-end", " etf", "debenture", "acquisition corp", "royalty trust", " ads", " adr", "beneficial interest")


FUND_IND = ("Investment Managers", "Finance Companies", "Finance/Investors Services")
FUND_WORDS = re.compile(r"fund|trust|investors|cmn shs|income|opportunit|investment corp|capital corp|precious metals|bdc|business development|specialty finance|lending", re.I)


def us_common(name, country, industry=None, symbol=None):
    """미국 본사 보통주만: ADR(해외 기업, 재무 통화가 달라 PER이 틀어짐)·펀드·신탁·우선주·스팩·폐쇄형 펀드 제외"""
    n = " " + (name or "").lower()
    if (country or "") != "United States" or any(b in n for b in US_BAD): return False
    if industry == "Trusts Except Educational Religious and Charitable": return False
    if industry in FUND_IND and FUND_WORDS.search(name or ""): return False
    # 업종 정보가 비어 있는 투자회사·폐쇄형 펀드(예: Central Securities Corporation)
    if not industry and (FUND_WORDS.search(name or "") or re.search(r"securities corp|investors inc|investment co", name or "", re.I)): return False
    if symbol and symbol in set(UNI.get("exclude_us", [])): return False
    return True


def us_universe(n):
    rows = None
    waits = (0, 20, 60) if US_UNI.exists() else (0, 20, 60, 120, 300)
    for wait in waits:   # 나스닥 서버가 가끔 빈 응답(data=null)을 준다 → 잠시 뒤 다시
        time.sleep(wait)
        try:
            r = requests.get("https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true", headers=UA, timeout=60).json()
            rows = ((r or {}).get("data") or {}).get("rows")
        except Exception as e:  # noqa: BLE001
            print("  ! 나스닥 종목 목록 실패:", e)
        if rows:
            break
        print(f"  ! 나스닥 종목 목록이 비어 있음 - 다시 시도")
    if not rows:
        # 나스닥 서버가 막혀 있으면 직전에 받아 둔 명단으로 진행(주가·재무는 새로 받음)
        if US_UNI.exists():
            saved = json.loads(US_UNI.read_text(encoding="utf-8"))
            print(f"  ! 나스닥 종목 목록을 받지 못해 직전 명단({saved.get('saved_at')}, {len(saved['stocks'])}개)으로 진행")
            return saved["stocks"][:n]
        raise RuntimeError("나스닥 종목 목록을 받지 못했습니다(5번 시도).")
    out = []
    for x in rows:
        sym, nm = x["symbol"].strip(), x["name"]
        if not sym or "^" in sym or len(sym) > 5 or not us_common(nm, x.get("country"), x.get("industry"), sym):
            continue
        out.append({"ticker": sym.replace("/", "-").replace(".", "-"), "code": sym, "name": nm.replace(" Common Stock", "").replace(" Class A", " (A)"),
                    "market": "US", "country": x.get("country"), "industry": x.get("industry"), "sector_hint": x.get("sector"), "cap_hint": num(x.get("marketCap"))})
    out.sort(key=lambda x: -x["cap_hint"])
    # 같은 회사의 여러 주식 종류(예: 알파벳 A/C, 버크셔 A/B)는 시가총액이 큰 하나만 남김
    import re
    seen, uniq = set(), []
    for x in out:
        key = re.split(r" Class | \(| Common| Capital Stock| Ordinary", x["name"])[0].strip().lower()
        if key in seen: continue
        seen.add(key); uniq.append(x)
    US_UNI.write_text(json.dumps({"saved_at": NOW.isoformat(timespec="minutes"), "stocks": uniq},
                                 ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return uniq[:n]


def download_prices(tickers, chunk=300):
    prices = {}
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
        for attempt in range(3):
            try:
                raw = yf.download(part, period="6y", interval="1d", auto_adjust=True, progress=False, threads=True, group_by="column")
                break
            except Exception as e:
                print("주가 재시도", i, repr(e)[:80], flush=True); time.sleep(10 * (attempt + 1)); raw = None
        if raw is None or raw.empty: continue
        close = raw["Close"]
        for t in part:
            if t not in close: continue
            s = close[t].dropna()
            if len(s) < 30: continue
            idx = s.index[-760:]
            p = {"first": str(s.index[0].date()), "d": [str(x.date()) for x in idx], "c": [round(float(v), 4) for v in s.loc[idx].values]}
            for k, col in (("h", "High"), ("l", "Low"), ("v", "Volume")):
                cs = raw[col][t].reindex(idx)
                p[k] = [None if pd.isna(v) else round(float(v), 4) for v in cs.values]
            m = s.groupby([s.index.year, s.index.month]).tail(1)
            p["m"] = [[str(k.date()), round(float(v), 4)] for k, v in m.items()]
            prices[t] = p
        print("주가", min(i + chunk, len(tickers)), "/", len(tickers), flush=True)
        time.sleep(1)
    return prices


def row(df, *names):
    for n in names:
        if df is not None and n in df.index:
            s = df.loc[n].dropna()
            if len(s): return {str(k.date()): float(v) for k, v in s.items()}
    return {}


def fundamentals(tk):
    T = yf.Ticker(tk)
    inc, bal, fi = T.income_stmt, T.balance_sheet, T.fast_info
    try: info = T.info or {}
    except Exception: info = {}
    div = T.dividends
    dps = {}
    if div is not None and len(div):
        g = div.groupby(div.index.year).sum(); dps = {int(y): float(v) for y, v in g.items()}
    return {"net_income": row(inc, "Net Income", "Net Income Common Stockholders"),
            "revenue": row(inc, "Total Revenue", "Operating Revenue"),
            "equity": row(bal, "Stockholders Equity", "Common Stock Equity"),
            "liabilities": row(bal, "Total Liabilities Net Minority Interest", "Total Liabilities"),
            "shares": float(fi.get("shares") or info.get("sharesOutstanding") or 0) or None,
            "currency": fi.get("currency"), "sector": info.get("sector"), "dps": dps,
            "fetched": NOW.date().isoformat()}


def refresh_fundamentals(stocks):
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    days = UNI.get("fund_refresh_days", 28)
    def age(t):
        f = cache.get(t, {}).get("fetched")
        return 9999 if not f else (NOW.date() - dt.date.fromisoformat(f)).days
    todo = sorted((s["ticker"] for s in stocks if age(s["ticker"]) >= days), key=lambda t: -age(t))[:FUND_MAX]
    print("재무 새로 받기", len(todo), "개 (캐시", len(cache), ")", flush=True)
    fails, done = 0, 0
    def job(t):
        for a in range(3):
            try: return t, fundamentals(t)
            except Exception: time.sleep(3 + 5 * a)
        return t, None
    with ThreadPoolExecutor(max_workers=UNI.get("fund_threads", 4)) as ex:
        for f in as_completed([ex.submit(job, t) for t in todo]):
            t, v = f.result(); done += 1
            if v: cache[t] = v
            else: fails += 1
            if done % 100 == 0:
                print("재무", done, "/", len(todo), "실패", fails, flush=True)
                CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return cache, fails


def main():
    kr, us = kr_universe(UNI["kr_top_n"]), us_universe(UNI["us_top_n"])
    if LIMIT: kr, us = kr[:LIMIT], us[:LIMIT]
    stocks = kr + us
    print("종목 한국", len(kr), "미국", len(us), flush=True)
    prices = download_prices([s["ticker"] for s in stocks] + INDEXES)
    print("주가 받음", len(prices), flush=True)
    cache, fails = refresh_fundamentals([s for s in stocks if s["ticker"] in prices])
    for s in stocks:
        f = cache.get(s["ticker"])
        if f: s.update({k: v for k, v in f.items() if k != "fetched"})
        if s["ticker"] in prices and s.get("shares"):
            s["market_cap"] = s["shares"] * prices[s["ticker"]]["c"][-1]
        else:
            s["market_cap"] = s.get("cap_hint")
    with gzip.open(OUT, "wt", encoding="utf-8") as fh:
        json.dump({"collected_at": NOW.isoformat(timespec="minutes"), "stocks": stocks, "prices": prices, "fund_fails": fails}, fh, ensure_ascii=False, separators=(",", ":"))
    print("저장", OUT, "재무 실패", fails)


if __name__ == "__main__":
    main()
