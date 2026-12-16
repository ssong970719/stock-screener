"""outlook_2027_summary.md(보고서 요약) + 업종 대응표 → sectors_config.json (보고서가 바뀔 때만 다시 실행)"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MD = (ROOT / "outlook_2027_summary.md").read_text(encoding="utf-8")

# 보고서 분야 → 네이버 업종(한국) / 나스닥 industry(미국)
MAP = {
    "반도체": (["반도체와반도체장비"], ["Semiconductors"]),
    "스마트폰": (["핸드셋"], ["Telecommunications Equipment", "Computer Manufacturing"]),
    "디스플레이": (["디스플레이장비및부품", "디스플레이패널"], ["Electronic Components"]),
    "자동차": (["자동차", "자동차부품"], ["Auto Manufacturing", "Auto Parts:O.E.M.", "Motor Vehicles"]),
    "철강": (["철강", "비철금속"], ["Steel/Iron Ore", "Aluminum", "Metal Fabrications"]),
    "조선": (["조선"], []),
    "해운": (["해운사"], ["Marine Transportation"]),
    "정유·화학": (["석유와가스", "화학"], ["Oil Refining/Marketing", "Integrated oil Companies", "Major Chemicals", "Specialty Chemicals"]),
    "에너지·유틸리티": (["전기유틸리티", "가스유틸리티", "복합유틸리티", "에너지장비및서비스"],
                  ["Electric Utilities: Central", "Power Generation", "Natural Gas Distribution", "Water Supply"]),
    "전력·인프라": (["전기장비", "전기제품"], ["Electrical Products", "Water Sewer Pipeline Comm & Power Line Construction"]),
    "제약·바이오": (["제약", "생물공학", "생명과학도구및서비스"],
               ["Biotechnology: Pharmaceutical Preparations", "Biotechnology: Biological Products (No Diagnostic Substances)", "Other Pharmaceuticals"]),
    "건설": (["건설", "건축자재", "건축제품"], ["Engineering & Construction", "Homebuilding", "Building Materials", "Building Products"]),
    "항공": (["항공사"], ["Air Freight/Delivery Services"]),
    "게임": (["게임엔터테인먼트"], []),
    "미디어·엔터테인먼트": (["방송과엔터테인먼트", "양방향미디어와서비스", "광고"], ["Movies/Entertainment", "Broadcasting", "Cable & Other Pay Television Services"]),
    "유통": (["백화점과일반상점", "인터넷과카탈로그소매", "식품과기본식료품소매", "전문소매"], ["Department/Specialty Retail Stores", "Other Specialty Stores", "Food Chains"]),
    "식품": (["식품", "음료"], ["Packaged Foods", "Beverages (Production/Distribution)", "Meat/Poultry/Fish", "Specialty Foods"]),
    "패션": (["섬유,의류,신발,호화품"], ["Apparel", "Clothing/Shoe/Accessory Stores", "Shoe Manufacturing"]),
    "화장품": (["화장품"], ["Package Goods/Cosmetics"]),
    "은행": (["은행"], ["Major Banks", "Commercial Banks", "Banks"]),
    "증권": (["증권"], ["Investment Bankers/Brokers/Service"]),
    "카드": (["카드", "기타금융"], ["Finance: Consumer Services"]),
    "보험": (["손해보험", "생명보험"], ["Property-Casualty Insurers", "Life Insurance"]),
    "저축은행·상호금융": ([], ["Savings Institutions"]),
    "디지털자산": ([], []),
}
DIR = {"긍정": "up", "중립": "flat", "부정": "down"}


def bullets(block, head):
    m = re.search(r"\*\*" + head + r"\*\*\s*\n((?:\s+- .*\n?)+)", block)
    return [re.sub(r"\*\*", "", x.strip()[2:]) for x in m.group(1).splitlines() if x.strip().startswith("- ")] if m else []


def main():
    secs = []
    table = {}
    for row in re.findall(r"^\| ([^|]+?) \| ([▲■▼][^|]*?) \| ([^|]+?) \|$", MD, re.M):
        table[row[0].strip()] = row[2].strip()
    for m in re.finditer(r"^### 3-\d+\. (.+?) — (긍정|중립|부정) \(([^)]*)\)\n(.*?)(?=^### |^## )", MD, re.S | re.M):
        name, tone, pages, block = m.group(1).strip(), m.group(2), m.group(3), m.group(4)
        title = re.search(r"\*\*제목\*\*: \"?(.+?)\"?$", block, re.M)
        kr, us = MAP.get(name, ([], []))
        secs.append({"name": name, "dir": DIR[tone], "tone": tone, "pages": pages,
                     "title": title.group(1).strip('"') if title else "", "oneline": table.get(name, ""),
                     "reasons": bullets(block, "핵심 근거")[:4], "risks": bullets(block, "위험 요인")[:3], "kr": kr, "us": us})
    order = {"up": 0, "flat": 1, "down": 2}
    secs.sort(key=lambda x: order[x["dir"]])
    cfg = {"report": {"title": "2027년 국내 경제·산업 전망", "publisher": "삼정KPMG 경제연구원", "basis": "자료 기준일 2026-11-30"},
           "macro": [
               "세계 성장률 '27년 3.4%(IMF), 한국은 기관별 2.4~4.1%로 보고서는 \"3~4%대 성장\"을 전망하되 반도체 쏠림이 크다.",
               "브렌트유 '27년 평균 86달러(EIA), 연말 70달러대 중반. 한국 소비자물가 '27년 2.4%.",
               "한국 재화수출 '27년 +8% 안팎(반도체 비중 40%대), 경상수지 5,400억 달러 흑자 전망(한국은행).",
               "미 10년물 금리 4%대 후반, 연준 '27년 말 금리 중위값 4.1%로 고금리가 이어진다."],
           "picks_per_method": 5, "sectors": secs}
    (ROOT / "sectors_config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(secs), "분야", [(s["name"], len(s["reasons"]), len(s["risks"])) for s in secs if not s["reasons"] or not s["title"]])


if __name__ == "__main__":
    main()
