"""네이버 증권 업종 분류(79개)로 한국 종목코드 → 업종 이름 표를 만든다 → data/kr_industry.json"""
import json
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "kr_industry.json"
H = {"User-Agent": "Mozilla/5.0"}
API = "https://m.stock.naver.com/api/stocks/industry"


def get(url):
    for wait in (0, 2, 5, 10):
        time.sleep(wait)
        try:
            return requests.get(url, headers=H, timeout=30).json()
        except Exception as e:
            err = e
    raise err


def main():
    groups = get(f"{API}?page=1&pageSize=100")["groups"]
    table = {}
    for g in groups:
        page = 1
        while True:
            d = get(f"{API}/{g['no']}?page={page}&pageSize=100")
            for s in d.get("stocks", []):
                table[s["itemCode"]] = g["name"]
            if page * 100 >= d.get("totalCount", 0):
                break
            page += 1
            time.sleep(0.2)
        time.sleep(0.2)
    OUT.write_text(json.dumps({"groups": [g["name"] for g in groups], "codes": table}, ensure_ascii=False), encoding="utf-8")
    print(f"업종 {len(groups)}개, 종목 {len(table)}개 → {OUT}")


if __name__ == "__main__":
    main()
