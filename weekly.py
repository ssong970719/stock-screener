"""4) 주간 요약: latest.json 에 '몇 월 몇 주차'와 원/달러 환율을 붙이고,
기법별 상위 5종목(이름·가격)을 site/data/history.json 에 주마다 한 줄씩 쌓는다.
주차는 그 주 목요일이 속한 달 기준(월요일 시작)."""
import json, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LATEST = ROOT / "site" / "data" / "latest.json"
HIST = ROOT / "site" / "data" / "history.json"
KEEP = 104  # 2년치


def week_of(day):
    th = day + dt.timedelta(days=3 - day.weekday())
    return th.year, th.month, (th.day - 1) // 7 + 1


def usdkrw():
    try:
        import yfinance as yf
        s = yf.Ticker("KRW=X").history(period="10d")["Close"].dropna()
        return round(float(s.iloc[-1]), 1), str(s.index[-1].date())
    except Exception as e:
        print("환율 실패", e)
        return None, None


def picks(g):
    out = {}
    for mk in ("KR", "US"):
        out[mk] = [{"name": p["name"], "price": (round(p["price"]) if p.get("currency") == "KRW" else round(p["price"], 2)) if p.get("price") else None,
                    "cur": p.get("currency"), **({"near": True} if p.get("near") else {})}
                   for p in (g.get("picks") or {}).get(mk, [])[:5]]
    return out


def main():
    d = json.loads(LATEST.read_text(encoding="utf-8"))
    t = dt.datetime.fromisoformat(d["updated"])
    y, m, w = week_of(t.date())
    rate, rdate = usdkrw()
    d["week"] = {"key": f"{y}-{m:02d}-{w}", "label": f"{y}년 {m}월 {w}주차", "short": f"{m}월 {w}주차"}
    d["fx"] = {"usdkrw": rate, "date": rdate}
    LATEST.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    groups = []
    if d.get("composite"): groups.append({"kind": "fund", "name": "종합", **picks(d["composite"])})
    for g in d.get("methods", {}).values(): groups.append({"kind": "fund", "name": g["name"], **picks(g)})
    ch = d.get("chart") or {}
    if ch.get("composite"): groups.append({"kind": "chart", "name": "차트 종합", **picks(ch["composite"])})
    for g in (ch.get("methods") or {}).values(): groups.append({"kind": "chart", "name": g["name"], **picks(g)})
    entry = {**d["week"], "updated": d["updated"], "fx": d["fx"], "groups": groups}

    hist = json.loads(HIST.read_text(encoding="utf-8")) if HIST.exists() else []
    hist = [h for h in hist if h.get("key") != entry["key"]] + [entry]
    hist.sort(key=lambda h: h["updated"])
    HIST.write_text(json.dumps(hist[-KEEP:], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(entry["label"], "환율", rate, rdate, "묶음", len(groups), "기록", len(hist))


if __name__ == "__main__":
    main()
