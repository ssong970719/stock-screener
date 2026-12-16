"""분야별 전망 페이지 자료: 2027 경제·산업 전망 보고서의 분야마다, 그 분야 종목 중 기법별 상위 종목을 뽑는다.

입력: sectors_config.json(분야·전망·업종 대응표), data/scores_all.json(score.py 가 만든 종목별 점수),
      data/kr_industry.json(kr_industry.py 가 만든 한국 업종표), methods.json(기법 이름·종합 비중)
출력: site/data/sectors.json
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "sectors_config.json").read_text(encoding="utf-8"))
M = json.loads((ROOT / "methods.json").read_text(encoding="utf-8"))
SC = json.loads((ROOT / "data" / "scores_all.json").read_text(encoding="utf-8"))
KRI = json.loads((ROOT / "data" / "kr_industry.json").read_text(encoding="utf-8"))["codes"]
N = CFG.get("picks_per_method", 3)


def method_list():
    out = []
    corp = [k for k, v in M["methods"].items() if v.get("enabled", True)]
    out.append({"key": "corp_all", "name": M.get("composite", {}).get("name", "종합"), "group": "corp", "summary": M.get("composite", {}).get("summary", "")})
    out += [{"key": k, "name": M["methods"][k]["name"], "group": "corp", "summary": M["methods"][k].get("summary", "")} for k in corp]
    G = M.get("chart_group", {})
    chart = [k for k, v in G.get("methods", {}).items() if v.get("enabled", True)] if G.get("enabled", True) else []
    if chart:
        out.append({"key": "chart_all", "name": G.get("composite", {}).get("name", "차트 종합"), "group": "chart", "summary": G.get("composite", {}).get("summary", "")})
        out += [{"key": k, "name": G["methods"][k]["name"], "group": "chart", "summary": G["methods"][k].get("summary", "")} for k in chart]
    return out, corp, chart


def composite(sc, keys, cc):
    w = {k: cc.get("weights", {}).get(k, 1) for k in keys}
    ws = sum(w.values()) or 1
    unmet = cc.get("unmet_score", 0)
    return round(sum(w[k] * sc.get(k, unmet) for k in keys) / ws)


def comp_why(sc, keys, names):
    met = [k for k in keys if k in sc]
    best = sorted(met, key=lambda k: -sc[k])[:2]
    miss = [names[k] for k in keys if k not in sc]
    R = [f"{len(keys)}개 기법 중 {len(met)}개 조건 충족"]
    if best:
        R.append("강한 기법: " + ", ".join(f"{names[k]} {sc[k]}점" for k in best))
    if miss:
        R.append("미충족: " + ", ".join(miss))
    return R


def in_sector(s, sec):
    if s["mk"] == "KR":
        ind = KRI.get(s["c"])
        return ind in sec.get("kr", []), ind
    ind = s.get("industry") or ""
    return any(x.lower() == ind.lower() for x in sec.get("us", [])), ind


def main():
    methods, corp, chart = method_list()
    names = {m["key"]: m["name"] for m in methods}
    secs = []
    for sid, sec in enumerate(CFG["sectors"]):
        members = []
        for s in SC["stocks"]:
            ok, ind = in_sector(s, sec)
            if not ok:
                continue
            sc = dict(s.get("corp") or {})
            sc["corp_all"] = composite(s.get("corp") or {}, corp, M.get("composite", {}))
            ch = s.get("chart") or {}
            sc.update(ch)
            if chart:
                sc["chart_all"] = composite(ch, chart, M.get("chart_group", {}).get("composite", {}))
            members.append((s, ind, sc))
        picks = {}
        for m in methods:
            k = m["key"]
            for mk in ("KR", "US"):
                rows = sorted(((sc[k], s, ind) for s, ind, sc in members if s["mk"] == mk and sc.get(k) is not None and (k.endswith("_all") is False or sc[k] > 0)),
                              key=lambda x: -x[0])[:N]
                def why(s):
                    if k == "corp_all":
                        return comp_why(s.get("corp") or {}, corp, names)
                    if k == "chart_all":
                        return comp_why(s.get("chart") or {}, chart, names)
                    return (s.get("why") or {}).get(k, [])
                picks.setdefault(k, {})[mk] = [{"name": s["n"], "code": s["c"], "ticker": s["t"], "industry": ind, "price": s["price"],
                                                "cur": s["cur"], "score": v, "why": why(s), "m": s.get("m", {}),
                                                "scores": {**(s.get("corp") or {}), **(s.get("chart") or {})}} for v, s, ind in rows]
        picks = {k: {mk: [{"name": x["name"], "score": x["score"]} for x in v[mk][:3]] for mk in v} for k, v in picks.items() if k in ("corp_all", "chart_all")}
        secs.append({k: sec[k] for k in sec if k not in ("kr", "us")} | {"id": sid,
            "kr_industries": sec.get("kr", []), "us_industries": sec.get("us", []),
            "count": {mk: sum(1 for s, _, _ in members if s["mk"] == mk) for mk in ("KR", "US")},
            "picks": picks})
        print(sec["name"], {mk: sum(1 for s, _, _ in members if s["mk"] == mk) for mk in ("KR", "US")})
    out = {"updated": SC.get("updated"), "report": CFG.get("report", {}), "macro": CFG.get("macro", []),
           "methods": methods, "picks_per_method": N, "medians": SC.get("medians", {}), "sectors": secs}
    p = ROOT / "site" / "data" / "sectors.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("→", p)


if __name__ == "__main__":
    main()
