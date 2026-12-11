"""차트 기법 5가지(일봉 OHLCV만 사용). score.py 에서 불러 쓴다.
규칙 수치는 methods.json 의 chart_group 에서 읽는다(사이트용 제안값)."""
import math


def sma(x, n):
    out, s = [None] * len(x), 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n: s -= x[i - n]
        if i >= n - 1: out[i] = s / n
    return out


def rsi(c, n=14):
    out = [None] * len(c)
    if len(c) <= n: return out
    g = sum(max(c[i] - c[i - 1], 0) for i in range(1, n + 1)) / n
    l = sum(max(c[i - 1] - c[i], 0) for i in range(1, n + 1)) / n
    def val(g, l): return 50.0 if g == l == 0 else 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    out[n] = val(g, l)
    for i in range(n + 1, len(c)):
        g = (g * (n - 1) + max(c[i] - c[i - 1], 0)) / n
        l = (l * (n - 1) + max(c[i - 1] - c[i], 0)) / n
        out[i] = val(g, l)
    return out


def r(x, k=4):
    return None if x is None else round(x, k)


class Series:
    """최근 520거래일 OHLCV와 지표."""
    def __init__(self, p):
        n = len(p.get("v") or [])
        self.ok = n >= 300
        if not self.ok: return
        self.d = p["d"][-n:]; self.c = p["c"][-n:]
        h, l, v = p["h"], p["l"], p["v"]
        # 결측은 종가로 대체(고가·저가), 거래량 결측은 0
        self.h = [hh if hh is not None else cc for hh, cc in zip(h, self.c)]
        self.l = [ll if ll is not None else cc for ll, cc in zip(l, self.c)]
        self.v = [vv or 0.0 for vv in v]
        c = self.c
        self.s50, self.s150, self.s200 = sma(c, 50), sma(c, 150), sma(c, 200)
        self.rsi = rsi(c)
        self.m20 = sma(c, 20)
        self.up, self.lo, self.bw = [None] * n, [None] * n, [None] * n
        for i in range(19, n):
            w = c[i - 19:i + 1]; m = self.m20[i]
            sd = math.sqrt(sum((x - m) ** 2 for x in w) / 20)
            self.up[i], self.lo[i] = m + 2 * sd, m - 2 * sd
            self.bw[i] = (4 * sd) / m if m else None
        self.obv = [0.0] * n
        for i in range(1, n):
            self.obv[i] = self.obv[i - 1] + (self.v[i] if c[i] > c[i - 1] else -self.v[i] if c[i] < c[i - 1] else 0)
        self.obv20 = sma(self.obv, 20)

    def u20(self, i, k=20): return max(self.h[i - k:i])
    def rv(self, i, k=20):
        base = sum(self.v[i - k:i]) / k
        return self.v[i] / base if base > 0 else None
    def bwpct(self, i, k=126):
        if i < k + 19 or self.bw[i] is None: return None
        prev = [b for b in self.bw[i - k:i] if b is not None]
        return sum(1 for b in prev if b <= self.bw[i]) / len(prev) if prev else None


def window(S, n):
    return slice(len(S.c) - n, len(S.c))


def ser(S, arr, n, k=4):
    sl = window(S, n)
    return [r(x, k) for x in arr[sl]]


def evaluate(key, S, cfg, W):
    """반환: dict(met, feats{지표: 값}, near(근접도, 클수록 가까움), reasons, chart)"""
    c, t = S.c, len(S.c) - 1
    C = c[t]
    above200 = S.s200[t] is not None and C > S.s200[t]
    res = {"met": False, "feats": {}, "near": None, "reasons": [], "chart": None}
    if key == "trend":
        hi52, lo52 = max(S.h[-252:]), min(S.l[-252:])
        s50, s150, s200 = S.s50[t], S.s150[t], S.s200[t]
        conds = [
            ("주가 > 50일선", C > s50), ("50일선 > 150일선", s50 > s150), ("150일선 > 200일선", s150 > s200),
            ("200일선이 한 달 전보다 높음", s200 > S.s200[t - 20]),
            (f"52주 저점보다 {round((cfg['low_gap']-1)*100)}% 이상 위", C >= lo52 * cfg["low_gap"]),
            (f"52주 고점에서 {round((1-cfg['high_gap'])*100)}% 이내", C >= hi52 * cfg["high_gap"]),
            (f"50일선과 차이 {round(cfg['max_extension']*100)}% 이하(과열 아님)", C / s50 - 1 <= cfg["max_extension"]),
        ]
        k = sum(1 for _, ok in conds if ok)
        res["met"] = k == len(conds)
        rs = 0.4 * (C / c[t - 63] - 1) + 0.2 * (C / c[t - 126] - 1) + 0.2 * (C / c[t - 189] - 1) + 0.2 * (C / c[t - 252] - 1)
        res["feats"] = {"rs": rs}
        res["near"] = k + max(min(rs, 1), -1) * 0.5
        res["reasons"] = [f"정배열 조건 {k}/{len(conds)}개 충족", f"3·6·9·12개월 가중 상승률 {rs*100:+.0f}%",
                          f"52주 고점 대비 {(C/hi52-1)*100:+.0f}%"]
        n = 252
        res["chart"] = {"kind": "trend", "d": S.d[-n:], "c": ser(S, c, n), "s50": ser(S, S.s50, n), "s150": ser(S, S.s150, n),
                        "s200": ser(S, S.s200, n), "hi52": hi52, "lo52": lo52, "checks": [[a, b] for a, b in conds]}
        return res
    if key == "breakout":
        K = cfg["channel_days"]; best = None
        for s in range(t, t - W, -1):
            u = S.u20(s, K); rv = S.rv(s, K)
            if c[s] > u and rv and rv >= cfg["min_volume_ratio"] and S.s200[s] and c[s] > S.s200[s] and C > u and above200:
                best = (s, u, rv); break
        hi52 = max(S.h[-252:])
        near52 = C / hi52
        if best:
            s, u, rv = best
            res["met"] = True
            res["feats"] = {"volume_ratio": min(rv, 3), "near_52w_high": near52}
            res["reasons"] = [f"{S.d[s][5:].replace('-', '/')} 종가가 직전 {K}일 고점을 돌파", f"그날 거래량이 20일 평균의 {rv:.1f}배",
                              f"현재가가 52주 고점의 {near52*100:.0f}% 위치"]
        else:
            u = S.u20(t, K)
            res["near"] = (C / u) if above200 else None
            res["reasons"] = [f"최근 {W}거래일 안에 거래량을 실은 돌파 없음", f"현재가가 {K}일 고점의 {C/u*100:.0f}% 위치"]
        n = 130
        ch = [r(S.u20(i, K)) for i in range(len(c) - n, len(c))]
        res["chart"] = {"kind": "breakout", "d": S.d[-n:], "c": ser(S, c, n), "ch": ch, "vol": ser(S, S.v, n, 0),
                        "vavg": [r(sum(S.v[i - K:i]) / K, 0) for i in range(len(c) - n, len(c))],
                        "event": (S.d[best[0]] if best else None), "hi52": hi52}
        return res
    if key == "pullback":
        uptrend = above200 and S.s50[t] > S.s200[t]
        lowest, s_low = 101, None
        for s in range(t, t - W, -1):
            if S.rsi[s] is not None and S.rsi[s] < lowest: lowest, s_low = S.rsi[s], s
        R = S.rsi[t]
        ok = uptrend and lowest <= cfg["rsi_low"] and cfg["rsi_recover_min"] <= R <= cfg["rsi_recover_max"] and s_low != t
        res["met"] = ok
        trend_str = S.s50[t] / S.s200[t] - 1
        if ok:
            res["feats"] = {"trend": trend_str, "dip": -lowest, "recovery": R - lowest}
            res["reasons"] = [f"{S.d[s_low][5:].replace('-', '/')} RSI {lowest:.0f}까지 밀림(과매도 {cfg['rsi_low']} 이하)",
                              f"지금 RSI {R:.0f}로 회복 중", f"50일선이 200일선보다 {trend_str*100:.0f}% 위(상승 추세 유지)"]
        else:
            res["near"] = (-(lowest - cfg["rsi_low"])) if uptrend else None
            res["reasons"] = [f"최근 {W}거래일 최저 RSI {lowest:.0f} (기준 {cfg['rsi_low']} 이하)", f"지금 RSI {R:.0f}",
                              "상승 추세 " + ("유지" if uptrend else "아님")]
        n = 130
        res["chart"] = {"kind": "pullback", "d": S.d[-n:], "c": ser(S, c, n), "s50": ser(S, S.s50, n), "s200": ser(S, S.s200, n),
                        "rsi": ser(S, S.rsi, n, 1), "rsi_low": cfg["rsi_low"], "event": S.d[s_low] if s_low is not None else None}
        return res
    if key == "squeeze":
        best = None
        for s in range(t, t - W, -1):
            if S.up[s] is None or S.up[s - 1] is None: continue
            pre = [S.bwpct(j) for j in range(s - 5, s)]
            pre = [p for p in pre if p is not None]
            rv = S.rv(s)
            if pre and min(pre) <= cfg["squeeze_pct"] and c[s] > S.up[s] and c[s - 1] <= S.up[s - 1] and rv and rv >= cfg["min_volume_ratio"] and above200 and C > S.m20[t]:
                best = (s, min(pre), rv); break
        if best:
            s, p, rv = best
            res["met"] = True
            res["feats"] = {"tight": -p, "volume_ratio": min(rv, 3)}
            res["reasons"] = [f"돌파 직전 밴드 폭이 6개월 중 하위 {max(p,0.01)*100:.0f}%로 좁아짐", f"{S.d[s][5:].replace('-', '/')} 종가가 위쪽 밴드를 뚫음",
                              f"그날 거래량 20일 평균의 {rv:.1f}배"]
        else:
            p = S.bwpct(t)
            res["near"] = (-p) if (above200 and p is not None) else None
            res["reasons"] = [f"최근 {W}거래일 안에 수축 후 돌파 없음", f"지금 밴드 폭은 6개월 중 하위 {p*100:.0f}%" if p is not None else "밴드 자료 부족"]
        n = 130
        res["chart"] = {"kind": "squeeze", "d": S.d[-n:], "c": ser(S, c, n), "up": ser(S, S.up, n), "lo": ser(S, S.lo, n), "m20": ser(S, S.m20, n),
                        "bw": ser(S, S.bw, n), "event": S.d[best[0]] if best else None}
        return res
    if key == "obv":
        vsum = sum(S.v[t - 19:t + 1])
        f20 = (S.obv[t] - S.obv[t - 20]) / vsum if vsum > 0 else None
        r20 = C / c[t - 20] - 1
        ok = above200 and f20 is not None and f20 >= cfg["min_flow"] and S.obv[t] > S.obv20[t]
        res["met"] = ok
        if ok:
            res["feats"] = {"flow": f20, "r20": r20}
        else:
            res["near"] = f20 if above200 else None
        res["reasons"] = [f"최근 20일 거래량 흐름 {f20*100:+.0f}% (기준 +{cfg['min_flow']*100:.0f}% 이상)" if f20 is not None else "거래량 자료 부족",
                          "OBV가 20일 평균 " + ("위" if S.obv[t] > S.obv20[t] else "아래"), f"최근 20일 주가 {r20*100:+.1f}%"]
        n = 130
        base = S.obv[len(c) - n]
        res["chart"] = {"kind": "obv", "d": S.d[-n:], "c": ser(S, c, n), "s200": ser(S, S.s200, n),
                        "obv": [r(x - base, 0) for x in S.obv[-n:]], "obv20": [None if x is None else r(x - base, 0) for x in S.obv20[-n:]]}
        return res
