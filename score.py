"""2) data/raw.json 을 읽어 안정 회사를 거르고, methods.json 의 기법별로 점수를 매겨
시장(한국/미국)별 상위 종목과 차트용 자료를 site/data/latest.json 에 쓴다.
사용법: python score.py
"""
import json, math, gzip, bisect, statistics as st, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "methods.json").read_text(encoding="utf-8"))
with gzip.open(ROOT / "data" / "raw.json.gz", "rt", encoding="utf-8") as _f:
    RAW = json.load(_f)
OUT = ROOT / "site" / "data" / "latest.json"
PRICES = RAW["prices"]
INDEX = {"KR": "069500.KS", "US": "^GSPC"}  # 코스피200은 야후에 지수가 없어 KODEX 200 ETF로 대신함
INDEX_NAME = {"KR": "코스피200", "US": "S&P500"}
UNIVERSE_NAME = {"KR": "코스피·코스닥 시총 상위", "US": "미국 상장 시총 상위"}
TODAY = dt.date.fromisoformat(RAW["collected_at"][:10])
LAST_FULL_YEAR = TODAY.year - 1


def yrs(d):  # {"2025-12-31": v} -> [(date, v)] 최신순
    return sorted(((dt.date.fromisoformat(k), v) for k, v in d.items()), reverse=True)


def pct_rank(vals, higher_better=True):
    """값 목록 -> 0~1 백분위(높을수록 좋음). None 은 None."""
    xs = sorted(v for v in vals if v is not None)
    n = len(xs)
    out = []
    for v in vals:
        if v is None or n == 0:
            out.append(None); continue
        lo = bisect.bisect_left(xs, v); eq = bisect.bisect_right(xs, v) - lo
        p = (lo + (eq - 1) / 2) / (n - 1) if n > 1 else 0.5
        out.append(p if higher_better else 1 - p)
    return out


def median(xs):
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    return st.median(xs) if xs else None


def series(t):
    p = PRICES.get(t)
    return (p["d"], p["c"]) if p else ([], [])


def mser(t):
    p = PRICES.get(t) or {}
    m = p.get("m") or []
    return [a for a, _ in m], [b for _, b in m]


def analyst_targets(tickers):
    """선정 종목만 애널리스트 1년 목표주가 평균(Yahoo, 한국은 없으면 네이버 컨센서스). data/target_cache.json 에 7일 보관."""
    import requests, yfinance as yf
    from concurrent.futures import ThreadPoolExecutor
    cp = ROOT / "data" / "target_cache.json"
    cache = json.loads(cp.read_text(encoding="utf-8")) if cp.exists() else {}
    today = TODAY.isoformat()
    todo = [t for t in tickers if not cache.get(t) or (TODAY - dt.date.fromisoformat(cache[t]["fetched"])).days >= 7]
    UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}
    def job(t):
        v = {"fetched": today, "mean": None, "low": None, "high": None, "n": None, "src": None}
        try:
            i = yf.Ticker(t).info or {}
            if i.get("targetMeanPrice"):
                v.update(mean=i["targetMeanPrice"], low=i.get("targetLowPrice"), high=i.get("targetHighPrice"), n=i.get("numberOfAnalystOpinions"), src="Yahoo")
        except Exception:
            pass
        if not v["mean"] and t.endswith((".KS", ".KQ")):
            try:
                ci = requests.get(f"https://m.stock.naver.com/api/stock/{t[:6]}/integration", headers=UA, timeout=20).json().get("consensusInfo") or {}
                if ci.get("priceTargetMean"):
                    v.update(mean=float(ci["priceTargetMean"].replace(",", "")), src="네이버 컨센서스")
            except Exception:
                pass
        return t, v
    with ThreadPoolExecutor(4) as ex:
        for t, v in ex.map(job, todo): cache[t] = v
    cp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return cache


def outlook(t):
    """과거 월말 종가로 '아무 달에나 샀을 때 h개월 뒤 수익률'의 중간값과 25~75% 범위(예측 아님)."""
    _, mc = mser(t)
    out = []
    for h, label in ((3, "3개월"), (6, "6개월"), (12, "1년"), (24, "2년")):
        r = sorted(mc[i + h] / mc[i] - 1 for i in range(len(mc) - h) if mc[i] > 0)
        if len(r) < 12:
            out.append([label, None, None, None, len(r)]); continue
        q = lambda p: r[min(len(r) - 1, max(0, round(p * (len(r) - 1))))]
        out.append([label, round(q(0.5), 4), round(q(0.25), 4), round(q(0.75), 4), len(r)])
    return out


def monthly(d, c, years=5):
    start = (TODAY - dt.timedelta(days=365 * years)).isoformat()
    out, last = [], None
    for di, ci in zip(d, c):
        if di < start:
            continue
        m = di[:7]
        if out and last == m:
            out[-1] = [di, ci]
        else:
            out.append([di, ci]); last = m
    return out


def metrics(s):
    d, c = series(s["ticker"])
    m = {"ok": False}
    if len(c) < 260:
        m["why_out"] = "주가 기록 부족"; return m
    ni = yrs(s.get("net_income") or {}); eq = yrs(s.get("equity") or {}); li = yrs(s.get("liabilities") or {}); rv = yrs(s.get("revenue") or {})
    price = c[-1]
    mcap = s.get("market_cap") or ((s.get("shares") or 0) * price) or None
    m.update(price=price, mcap=mcap, currency=s.get("currency"), sector=s.get("sector") or s.get("sector_hint"))

    # 안정 조건
    sc = CFG["universe"]["stable"]
    first = dt.date.fromisoformat((PRICES.get(s["ticker"]) or {}).get("first", d[0]))
    if (TODAY - first).days < 365 * sc["min_price_years"] - 30:
        m["why_out"] = "상장 기간 짧음"; return m
    if len(ni) < sc["profit_years"] or any(v <= 0 for _, v in ni[: sc["profit_years"]]):
        m["why_out"] = f"최근 {sc['profit_years']}년 중 적자 또는 자료 없음"; return m
    if not eq or eq[0][1] <= 0 or not mcap:
        m["why_out"] = "자본·시가총액 자료 없음"; return m
    de = (li[0][1] / eq[0][1]) if li else None
    m["debt_to_equity"] = de
    if m["sector"] not in sc["debt_rule_skip_sectors"] and de is not None and de > sc["max_debt_to_equity"]:
        m["why_out"] = "부채비율 초과"; return m
    # 유동성: 최근 20거래일 평균 거래대금
    vv = (PRICES.get(s["ticker"]) or {}).get("v") or []
    tv = [c[i] * vv[i] for i in range(max(0, len(c) - 20), len(c)) if i < len(vv) and vv[i] is not None]
    m["traded_value_20d"] = (sum(tv) / len(tv)) if tv else None
    lim = (sc.get("min_traded_value_20d") or {}).get(s["market"])
    if lim and (m["traded_value_20d"] is None or m["traded_value_20d"] < lim):
        m["why_out"] = "거래대금 부족"; return m
    m["ok"] = True

    # 가치
    m["per"] = mcap / ni[0][1]
    m["pbr"] = mcap / eq[0][1]
    m["earnings_yield"] = 1 / m["per"]
    m["book_yield"] = 1 / m["pbr"]
    # 우량
    eqd = dict(eq)
    roes = [(y, v / eqd[y]) for y, v in ni[:4] if y in eqd and eqd[y] > 0]
    m["roe_by_year"] = [[str(y.year), round(r, 4)] for y, r in sorted(roes)]
    m["roe_3y"] = st.mean(r for _, r in roes[:3]) if roes else None
    m["net_margin"] = (ni[0][1] / rv[0][1]) if rv and rv[0][1] > 0 else None
    vals = [v for _, v in ni[:4]]
    m["profit_stability"] = -(st.pstdev(vals) / st.mean(vals)) if len(vals) >= 3 else None
    # 모멘텀
    mc = CFG["methods"]["momentum"]
    L, K = mc["lookback_days"], mc["skip_days"]
    m["return_12_1"] = c[-1 - K] / c[-1 - L] - 1 if len(c) > L else None
    m["ma200"] = sum(c[-200:]) / 200
    m["above_ma200"] = price > m["ma200"]
    # 저변동성
    r = [math.log(c[i] / c[i - 1]) for i in range(len(c) - 252, len(c)) if c[i - 1] > 0]
    m["volatility_1y"] = st.pstdev(r) * math.sqrt(252)
    peak, mdd = 0, 0
    for v in c[-252:]:
        peak = max(peak, v); mdd = min(mdd, v / peak - 1)
    m["max_drawdown_1y"] = mdd
    # 배당
    dps = {int(k): v for k, v in (s.get("dps") or {}).items()}
    full = [y for y in range(LAST_FULL_YEAR - 14, LAST_FULL_YEAR + 1)]
    paid = 0
    for y in reversed(full):
        if dps.get(y, 0) > 0: paid += 1
        else: break
    nocut = 0
    for y in reversed(full):
        if dps.get(y, 0) > 0 and dps.get(y - 1, 0) > 0 and dps[y] >= dps[y - 1] * 0.999: nocut += 1
        else: break
    last = dps.get(LAST_FULL_YEAR, 0)
    m["dps_by_year"] = [[str(y), round(dps.get(y, 0), 4)] for y in full[-10:]]
    m["paid_years"], m["no_cut_years"] = paid, nocut
    m["dps_growth_5y"] = ((last / dps[LAST_FULL_YEAR - 5]) ** 0.2 - 1) if last > 0 and dps.get(LAST_FULL_YEAR - 5, 0) > 0 else None
    m["yield"] = last / price if last else None
    m["payout"] = (last * s["shares"] / ni[0][1]) if last and s.get("shares") else None
    return m


def eligible(key, m):
    if not m["ok"]: return False
    req = CFG["methods"][key].get("require", {})
    if key == "value": return m["per"] > 0
    if key == "momentum": return m["return_12_1"] is not None and (m["above_ma200"] or not req.get("above_ma200"))
    if key == "dividend":
        return m["paid_years"] >= req.get("paid_years", 5) and m["payout"] is not None and m["payout"] <= req.get("max_payout", 0.8) and m["yield"]
    return True


LOWER_BETTER = {"volatility_1y"}  # 최대 낙폭은 음수라 0에 가까울수록(큰 값) 좋음


def chart(key, s, m, med):
    d, c = series(s["ticker"])
    if key in ("value", "quality", "dividend"):
        out = {"price": monthly(*mser(s["ticker"]), 5)}
        if key == "value" and med.get("per") and s.get("shares"):
            out["fair"] = [[str(y), med["per"] * v / s["shares"]] for y, v in sorted(yrs(s["net_income"]))]
            out["fair_per"] = med["per"]
        if key == "quality": out["roe"] = m["roe_by_year"]
        if key == "dividend": out["dps"] = m["dps_by_year"]
        return out
    if key == "momentum":
        n = 300
        ma = [None if i < 199 else sum(c[i - 199:i + 1]) / 200 for i in range(len(c))]
        L, K = CFG["methods"]["momentum"]["lookback_days"], CFG["methods"]["momentum"]["skip_days"]
        return {"price": [[a, b] for a, b in zip(d[-n:], c[-n:])], "ma200": [[a, round(b, 4)] for a, b in zip(d[-n:], ma[-n:]) if b],
                "from": [d[-1 - L], c[-1 - L]], "to": [d[-1 - K], c[-1 - K]]}
    if key == "lowvol":
        di, ci = series(INDEX[s["market"]])
        idx = dict(zip(di, ci)); pts = []
        start = d[-253]
        base_s = c[-253]; base_i = None
        for a, b in zip(d[-253:], c[-253:]):
            if a in idx:
                if base_i is None: base_i = idx[a]
                pts.append([a, round(b / base_s * 100, 2), round(idx[a] / base_i * 100, 2)])
        return {"norm": pts[::2] + ([pts[-1]] if len(pts) % 2 == 0 else []), "index_name": INDEX_NAME[s["market"]]}


def fmt_pct(x, d=1): return f"{x*100:.{d}f}%"


def reasons(key, m, med, mk):
    R = []
    if key == "value":
        R.append(f"PER {m['per']:.1f}배 · {mk} 안정 종목 중앙값 {med['per']:.1f}배보다 {abs(1-m['per']/med['per'])*100:.0f}% {'낮음' if m['per']<med['per'] else '높음'}")
        R.append(f"PBR {m['pbr']:.2f}배 · 중앙값 {med['pbr']:.2f}배")
    elif key == "quality":
        R.append(f"최근 3년 평균 ROE {fmt_pct(m['roe_3y'])} · 중앙값 {fmt_pct(med['roe_3y'])}")
        if m["net_margin"] is not None: R.append(f"순이익률 {fmt_pct(m['net_margin'])} · 중앙값 {fmt_pct(med['net_margin'])}")
        R.append("최근 몇 년 순이익이 모두 흑자" + (" · 변동이 작음" if m["profit_stability"] and m["profit_stability"] > (med["profit_stability"] or -9) else ""))
    elif key == "momentum":
        R.append(f"12개월 전→1개월 전 상승률 {fmt_pct(m['return_12_1'],0)} · 중앙값 {fmt_pct(med['return_12_1'],0)}")
        R.append(f"현재가가 200일 평균선보다 {fmt_pct(m['price']/m['ma200']-1,0)} 위")
    elif key == "lowvol":
        R.append(f"1년 변동성 {fmt_pct(m['volatility_1y'],0)} · 중앙값 {fmt_pct(med['volatility_1y'],0)}")
        R.append(f"1년 최대 낙폭 {fmt_pct(m['max_drawdown_1y'],0)} · 중앙값 {fmt_pct(med['max_drawdown_1y'],0)}")
    elif key == "dividend":
        R.append(f"배당을 줄이지 않은 해 {m['no_cut_years']}년 연속 · {m['paid_years']}년 연속 지급")
        if m["dps_growth_5y"] is not None: R.append(f"5년간 주당배당 연 {fmt_pct(m['dps_growth_5y'])} 증가")
        R.append(f"배당수익률 {fmt_pct(m['yield'])} · 이익 대비 배당 {fmt_pct(m['payout'],0)}")
    return R


CHART_SC = {}  # mk -> ticker -> {차트기법: 점수} (분야별 페이지용)
CHART_WHY = {}  # mk -> ticker -> {차트기법: 근거 문장}
MEDS = {}      # mk -> 중앙값
EVS = {}       # mk -> ticker -> (s, m, 차트 평가)
OKS = {}       # mk -> 안정 종목 [(s, m)]
ALL_SC = {}    # mk -> ticker -> {기업기법: 점수}


def chart_group(res, mk, ok):
    """차트 기법 묶음: 기법별 상위 N(충족 종목, 부족하면 근접 종목으로 채움) + 차트 종합."""
    import chart_methods as CM
    G = CFG.get("chart_group", {})
    if not G.get("enabled", True): return
    W, N = G.get("event_window_days", 10), CFG["picks_per_market"]
    keys = [k for k, v in G["methods"].items() if v.get("enabled", True)]
    out = res.setdefault("chart", {"methods": {}, "composite": None, "event_window_days": W})
    ev = {}  # ticker -> {key: result}
    for s, m in ok:
        S = CM.Series(PRICES.get(s["ticker"], {}))
        if not S.ok: continue
        ev[s["ticker"]] = (s, m, {k: CM.evaluate(k, S, G["methods"][k], W) for k in keys})
        CHART_WHY.setdefault(mk, {})[s["ticker"]] = {k: r["reasons"] for k, r in ev[s["ticker"]][2].items() if r["met"]}
    EVS[mk] = ev
    allsc = {}
    CHART_SC[mk] = allsc
    for k in keys:
        mc = G["methods"][k]
        met = [(s, m, e[k]) for s, m, e in ev.values() if e[k]["met"]]
        feats = list(met[0][2]["feats"].keys()) if met else []
        wts = mc.get("weights") or {f: 1 for f in feats}
        tot = [0.0] * len(met)
        for f in feats:
            for i, p in enumerate(pct_rank([x[2]["feats"].get(f) for x in met])): tot[i] += wts.get(f, 1) * (p or 0)
        ws = sum(wts.get(f, 1) for f in feats) or 1
        for sc, (s, _, _) in zip(tot, met): allsc.setdefault(s["ticker"], {})[k] = round(sc / ws * 100)
        ranked = [(round(sc / ws * 100), s, m, e) for sc, (s, m, e) in sorted(zip(tot, met), key=lambda x: -x[0])][:N]
        if len(ranked) < N and G.get("fill_near_miss", True):
            near = sorted(((e[k]["near"], s, m, e[k]) for s, m, e in ev.values() if not e[k]["met"] and e[k]["near"] is not None), key=lambda x: -x[0])
            ranked += [(None, s, m, e) for _, s, m, e in near[: N - len(ranked)]]
        M = out["methods"].setdefault(k, {"name": mc["name"], "summary": mc["summary"], "source": mc.get("source", ""), "evidence": mc.get("evidence", ""),
                                          "picks": {}, "eligible": {}})
        M["eligible"][mk] = len(met)
        M["picks"][mk] = [{"rank": i + 1, "ticker": s["ticker"], "outlook": outlook(s["ticker"]), "code": s["code"], "name": s["name"], "sector": m["sector"], "currency": m["currency"],
                           "score": sc, "near": sc is None, "price": m["price"], "reasons": e["reasons"], "chart": e["chart"]}
                          for i, (sc, s, m, e) in enumerate(ranked)]
    # 차트 종합
    cc = G.get("composite", {})
    if not cc.get("enabled", True): return
    w = {k: cc.get("weights", {}).get(k, 1) for k in keys}; wsum = sum(w.values()) or 1; unmet = cc.get("unmet_score", 0)
    rows = sorted(((sum(w[k] * allsc.get(t, {}).get(k, unmet) for k in keys) / wsum, s, m, allsc.get(t, {})) for t, (s, m, _) in ev.items()), key=lambda x: -x[0])
    C = out["composite"] or {"name": cc.get("name", "차트 종합"), "summary": cc.get("summary", ""), "weights": w, "unmet_score": unmet,
                             "labels": {k: G["methods"][k]["name"] for k in keys}, "picks": {}, "eligible": {}}
    out["composite"] = C
    C["eligible"][mk] = len(rows)
    picks = []
    for i, (tot, s, m, sc) in enumerate(sector_cap(rows, N, lambda r: r[2].get("sector"))):
        met_k = [k for k in keys if k in sc]
        best = sorted(met_k, key=lambda k: -sc[k])[:2]
        miss = [G["methods"][k]["name"] for k in keys if k not in sc]
        R = [f"5개 차트 기법 중 {len(met_k)}개 충족"]
        if best: R.append("강한 기법: " + ", ".join(f"{G['methods'][k]['name']} {sc[k]}점" for k in best))
        if miss: R.append("미충족: " + ", ".join(miss))
        d, c = series(s["ticker"])
        picks.append({"rank": i + 1, "ticker": s["ticker"], "outlook": outlook(s["ticker"]), "code": s["code"], "name": s["name"], "sector": m["sector"], "currency": m["currency"],
                      "score": round(tot), "price": m["price"], "reasons": R, "chart": {"scores": [[k, sc.get(k)] for k in keys], "price": monthly(*mser(s["ticker"]), 1)}})
    C["picks"][mk] = picks


def sector_cap(rows, n, sector_of, maxn=None):
    """점수순 rows 에서 같은 업종은 maxn 개까지만 골라 n 개를 채운다. 업종 미상은 서로 다른 업종으로 본다."""
    maxn = maxn or CFG.get("composite", {}).get("max_per_sector")
    if not maxn:
        return rows[:n]
    out, cnt = [], {}
    for r in rows:
        sec = sector_of(r)
        if sec:
            if cnt.get(sec, 0) >= maxn:
                continue
            cnt[sec] = cnt.get(sec, 0) + 1
        out.append(r)
        if len(out) >= n:
            break
    return out


def composite(res, mk, ok, allsc, mkname):
    """다섯 기법 점수를 비중대로 평균한 종합 순위. 조건을 못 채운 기법은 unmet_score(기본 0)점."""
    cc = CFG.get("composite", {})
    if not cc.get("enabled", True): return
    keys = [k for k in CFG["methods"] if CFG["methods"][k].get("enabled", True)]
    w = {k: cc.get("weights", {}).get(k, 1) for k in keys}
    wsum = sum(w.values()) or 1
    unmet = cc.get("unmet_score", 0)
    rows = []
    for s, m in ok:
        sc = allsc.get(s["ticker"], {})
        tot = sum(w[k] * sc.get(k, unmet) for k in keys) / wsum
        rows.append((tot, s, m, sc))
    rows.sort(key=lambda x: -x[0])
    C = res.setdefault("composite", {"name": cc.get("name", "종합"), "summary": cc.get("summary", ""), "weights": w, "unmet_score": unmet,
                                     "labels": {k: CFG["methods"][k]["name"] for k in keys}, "picks": {}, "eligible": {}})
    C["eligible"][mk] = len(rows)
    picks = []
    for i, (tot, s, m, sc) in enumerate(sector_cap(rows, CFG["picks_per_market"], lambda r: r[2].get("sector"))):
        met = [k for k in keys if k in sc]
        best = sorted(met, key=lambda k: -sc[k])[:2]
        miss = [CFG["methods"][k]["name"] for k in keys if k not in sc]
        R = [f"5개 기법 중 {len(met)}개 조건 충족"]
        if best: R.append("강한 기법: " + ", ".join(f"{CFG['methods'][k]['name']} {sc[k]}점" for k in best))
        if miss: R.append("조건 미충족: " + ", ".join(miss) + f" (각 {unmet}점으로 계산)")
        d, c = series(s["ticker"])
        picks.append({"rank": i + 1, "ticker": s["ticker"], "outlook": outlook(s["ticker"]), "code": s["code"], "name": s["name"], "sector": m["sector"], "currency": m["currency"],
                      "score": round(tot), "price": m["price"], "reasons": R,
                      "chart": {"scores": [[k, sc.get(k)] for k in keys], "price": monthly(*mser(s["ticker"]), 3)}})
    C["picks"][mk] = picks


def export_scores(mk, ok):
    """분야별 페이지(sectors.py)용: 안정 종목 전체의 기법별 점수를 data/scores_all.json 에 모은다."""
    p = ROOT / "data" / "scores_all.json"
    allx = json.loads(p.read_text(encoding="utf-8")) if mk != "KR" and p.exists() else {"updated": RAW["collected_at"], "stocks": []}
    if mk == "KR": allx = {"updated": RAW["collected_at"], "stocks": []}
    cs, gs, gw = ALL_SC.get(mk, {}), CHART_SC.get(mk, {}), CHART_WHY.get(mk, {})
    med = MEDS.get(mk, {})
    MKN = {"KR": "한국", "US": "미국"}[mk]
    keepm = ("per", "pbr", "roe_3y", "net_margin", "return_12_1", "volatility_1y", "max_drawdown_1y", "yield", "payout", "no_cut_years", "dps_growth_5y", "debt_to_equity")
    for s, m in ok:
        csc = cs.get(s["ticker"], {})
        why = {}
        for k in csc:
            try:
                why[k] = reasons(k, m, med, MKN)
            except Exception:
                pass
        why.update(gw.get(s["ticker"], {}))
        allx["stocks"].append({"t": s["ticker"], "c": s["code"], "n": s["name"], "mk": mk, "sector": m["sector"], "industry": s.get("industry"),
                               "cur": m["currency"], "price": m["price"], "mcap": m.get("mcap"),
                               "corp": csc, "chart": gs.get(s["ticker"], {}), "why": why,
                               "m": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items() if k in keepm and v is not None}})
    allx.setdefault("medians", {})[mk] = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in med.items()}
    p.write_text(json.dumps(allx, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def sector_pages(res):
    """2027 분야별 페이지: 분야 업종에 속한 종목만으로 기본 화면과 같은 구조의 자료를 만든다 → site/data/sector/<번호>.json
    점수는 시장 전체 기준 점수를 그대로 쓰고, 분야 종목 중 상위 N개를 고른다."""
    cfgp = ROOT / "sectors_config.json"
    kip = ROOT / "data" / "kr_industry.json"
    if not cfgp.exists() or not kip.exists():
        print("분야별 페이지 건너뜀(설정 없음)")
        return
    SCFG = json.loads(cfgp.read_text(encoding="utf-8"))
    KRI = json.loads(kip.read_text(encoding="utf-8"))["codes"]
    N = CFG["picks_per_market"]
    MK = {"KR": "한국", "US": "미국"}
    G = CFG.get("chart_group", {})
    ckeys = [k for k, v in G.get("methods", {}).items() if v.get("enabled", True)] if G.get("enabled", True) else []
    outdir = ROOT / "site" / "data" / "sector"
    outdir.mkdir(parents=True, exist_ok=True)
    for f in outdir.glob("*.json"):
        f.unlink()

    def member(sec, s):
        if s["market"] == "KR":
            return KRI.get(s["code"]) in sec.get("kr", [])
        ind = (s.get("industry") or "").lower()
        return any(x.lower() == ind for x in sec.get("us", []))

    for idx, sec in enumerate(SCFG["sectors"]):
        sr = {"updated": res["updated"], "markets": {}, "methods": {}, "stable_rule": res["stable_rule"],
              "sector": {k: sec.get(k) for k in ("name", "dir", "tone", "pages", "title", "oneline", "reasons", "risks")} | {"id": idx, "kr": sec.get("kr", []), "us": sec.get("us", [])}}
        for mk in ("KR", "US"):
            ok = [(s, m) for s, m in OKS.get(mk, []) if member(sec, s)]
            med = MEDS.get(mk, {})
            allsc = ALL_SC.get(mk, {})
            base = dict(res["markets"][mk])
            base.update(index=f"{sec['name']} 업종", universe=len(ok), stable=len(ok), excluded={})
            sr["markets"][mk] = base
            # 기업 기법
            for key, mc in CFG["methods"].items():
                if not mc.get("enabled", True): continue
                E = sorted(((allsc[s["ticker"]][key], s, m) for s, m in ok if key in allsc.get(s["ticker"], {})), key=lambda x: -x[0])
                M = sr["methods"].setdefault(key, {"name": mc["name"], "summary": mc["summary"], "weights": mc["weights"], "picks": {}, "eligible": {}})
                M["eligible"][mk] = len(E)
                M["picks"][mk] = [{"rank": i + 1, "ticker": s["ticker"], "outlook": outlook(s["ticker"]), "code": s["code"], "name": s["name"], "sector": m["sector"],
                                   "currency": m["currency"], "score": sc, "price": m["price"], "reasons": reasons(key, m, med, MK[mk]),
                                   "chart": chart(key, s, m, med)} for i, (sc, s, m) in enumerate(E[:N])]
            if ok:
                composite(sr, mk, ok, allsc, MK[mk])
            else:
                composite(sr, mk, [], allsc, MK[mk])
            # 차트 기법(시장 전체 점수 사용)
            if ckeys:
                csc, ev = CHART_SC.get(mk, {}), EVS.get(mk, {})
                out = sr.setdefault("chart", {"methods": {}, "composite": None, "event_window_days": G.get("event_window_days", 10)})
                mem = [s["ticker"] for s, _ in ok if s["ticker"] in ev]
                for k in ckeys:
                    mc = G["methods"][k]
                    E = sorted(((csc[t][k], t) for t in mem if k in csc.get(t, {})), key=lambda x: -x[0])
                    M = out["methods"].setdefault(k, {"name": mc["name"], "summary": mc["summary"], "source": mc.get("source", ""), "evidence": mc.get("evidence", ""),
                                                      "picks": {}, "eligible": {}})
                    M["eligible"][mk] = len(E)
                    picks = []
                    for i, (sc, t) in enumerate(E[:N]):
                        s, m, e = ev[t]
                        picks.append({"rank": i + 1, "ticker": t, "outlook": outlook(t), "code": s["code"], "name": s["name"], "sector": m["sector"], "currency": m["currency"],
                                      "score": sc, "near": False, "price": m["price"], "reasons": e[k]["reasons"], "chart": e[k]["chart"]})
                    M["picks"][mk] = picks
                cc = G.get("composite", {})
                w = {k: cc.get("weights", {}).get(k, 1) for k in ckeys}; wsum = sum(w.values()) or 1; unmet = cc.get("unmet_score", 0)
                rows = sorted(((sum(w[k] * csc.get(t, {}).get(k, unmet) for k in ckeys) / wsum, t) for t in mem), key=lambda x: -x[0])
                C = out["composite"] or {"name": cc.get("name", "차트 종합"), "summary": cc.get("summary", ""), "weights": w, "unmet_score": unmet,
                                         "labels": {k: G["methods"][k]["name"] for k in ckeys}, "picks": {}, "eligible": {}}
                out["composite"] = C
                C["eligible"][mk] = len(rows)
                picks = []
                for i, (tot, t) in enumerate(sector_cap([r for r in rows if r[0] > 0], N, lambda r: ev[r[1]][1].get("sector"))):
                    s, m, _ = ev[t]
                    sc = csc.get(t, {})
                    met_k = [k for k in ckeys if k in sc]
                    best = sorted(met_k, key=lambda k: -sc[k])[:2]
                    miss = [G["methods"][k]["name"] for k in ckeys if k not in sc]
                    R = [f"5개 차트 기법 중 {len(met_k)}개 충족"]
                    if best: R.append("강한 기법: " + ", ".join(f"{G['methods'][k]['name']} {sc[k]}점" for k in best))
                    if miss: R.append("미충족: " + ", ".join(miss))
                    picks.append({"rank": i + 1, "ticker": t, "outlook": outlook(t), "code": s["code"], "name": s["name"], "sector": m["sector"], "currency": m["currency"],
                                  "score": round(tot), "price": m["price"], "reasons": R, "chart": {"scores": [[k, sc.get(k)] for k in ckeys], "price": monthly(*mser(t), 1)}})
                C["picks"][mk] = picks
        (outdir / f"{idx}.json").write_text(json.dumps(sr, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("분야별 페이지", len(SCFG["sectors"]), "개 →", outdir)


def main():
    import collect as _C
    if not any("industry" in s for s in RAW["stocks"] if s["market"] == "US"):
        try:  # 예전 수집본: 국가 정보를 나스닥 목록에서 다시 받아 붙임
            import requests
            rr = requests.get("https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true", headers=_C.UA, timeout=60).json()["data"]["rows"]
            cmap = {x["symbol"].strip(): x for x in rr}
            for s in RAW["stocks"]:
                if s["market"] == "US":
                    x = cmap.get(s["code"]) or {}
                    s["country"], s["industry"] = x.get("country"), x.get("industry")
        except Exception as e:
            print("국가 정보 실패", e)
    RAW["stocks"] = [s for s in RAW["stocks"] if s["market"] != "US" or _C.us_common(s.get("name"), s.get("country"), s.get("industry"), s.get("code"))]
    rows = [(s, metrics(s)) for s in RAW["stocks"]]
    res = {"updated": RAW["collected_at"], "markets": {}, "methods": {}, "stable_rule": CFG["universe"]["stable"]}
    MK = {"KR": "한국", "US": "미국"}
    for mk in ("KR", "US"):
        R = [(s, m) for s, m in rows if s["market"] == mk]
        ok = [(s, m) for s, m in R if m["ok"]]
        med = {k: median([m.get(k) for _, m in ok]) for k in ["per", "pbr", "roe_3y", "net_margin", "profit_stability", "return_12_1", "volatility_1y", "max_drawdown_1y"]}
        MEDS[mk] = med
        OKS[mk] = ok
        out_why = {}
        for _, m in R:
            if not m["ok"]: out_why[m.get("why_out", "자료 오류")] = out_why.get(m.get("why_out", "자료 오류"), 0) + 1
        res["markets"][mk] = {"name": MK[mk], "index": UNIVERSE_NAME[mk], "bench": INDEX_NAME[mk], "universe": len(R), "stable": len(ok), "excluded": out_why,
                              "medians": med}
        allsc = {}  # ticker -> {기법: 0~100}
        for key, mc in CFG["methods"].items():
            if not mc.get("enabled", True): continue
            E = [(s, m) for s, m in ok if eligible(key, m)]
            total = [0.0] * len(E)
            for f, w in mc["weights"].items():
                pr = pct_rank([m.get(f) for _, m in E], f not in LOWER_BETTER)
                for i, p in enumerate(pr): total[i] += w * (p if p is not None else 0)
            wsum = sum(mc["weights"].values()) or 1
            for sc, (s, _) in zip(total, E): allsc.setdefault(s["ticker"], {})[key] = round(sc / wsum * 100)
            ranked = sorted(zip(total, E), key=lambda x: -x[0])[: CFG["picks_per_market"]]
            M = res["methods"].setdefault(key, {"name": mc["name"], "summary": mc["summary"], "weights": mc["weights"], "picks": {}, "eligible": {}})
            M["eligible"][mk] = len(E)
            M["picks"][mk] = [{
                "rank": i + 1, "ticker": s["ticker"], "outlook": outlook(s["ticker"]), "code": s["code"], "name": s["name"], "sector": m["sector"], "currency": m["currency"],
                "score": round(sc / wsum * 100), "price": m["price"],
                "reasons": reasons(key, m, med, MK[mk]),
                "m": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items() if k in ("per", "pbr", "roe_3y", "net_margin", "return_12_1", "volatility_1y", "max_drawdown_1y", "yield", "payout", "no_cut_years", "dps_growth_5y", "debt_to_equity")},
                "chart": chart(key, s, m, med),
            } for i, (sc, (s, m)) in enumerate(ranked)]
        ALL_SC[mk] = allsc
        composite(res, mk, ok, allsc, MK[mk])
        chart_group(res, mk, ok)
        export_scores(mk, ok)
    # 선정 종목에 애널리스트 목표주가 붙이기
    groups = list(res["methods"].values()) + [res.get("composite") or {}] + list((res.get("chart") or {}).get("methods", {}).values()) + [(res.get("chart") or {}).get("composite") or {}]
    allp = [p for g in groups for ps in (g.get("picks") or {}).values() for p in ps]
    tg = analyst_targets(sorted({p["ticker"] for p in allp}))
    for p in allp:
        v = tg.get(p["ticker"]) or {}
        if v.get("mean") and p.get("price"):
            p["target"] = {"mean": v["mean"], "low": v.get("low"), "high": v.get("high"), "n": v.get("n"), "src": v.get("src"),
                           "upside": round(v["mean"] / p["price"] - 1, 4)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    try:
        sector_pages(res)
    except Exception as e:
        print("분야별 페이지 실패:", e)
    for mk, v in res["markets"].items(): print(mk, "후보", v["universe"], "안정", v["stable"], v["excluded"])
    for k, v in res["methods"].items():
        print(k, {mk: [p["name"] for p in ps] for mk, ps in v["picks"].items()})
    for k, v in (res.get("chart", {}).get("methods") or {}).items():
        print("차트", k, v["eligible"], {mk: [p["name"] + ("(근접)" if p["near"] else "") for p in ps] for mk, ps in v["picks"].items()})


if __name__ == "__main__":
    main()
