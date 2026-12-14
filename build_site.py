"""3) site/index.html(본문만 있는 형식)을 일반 웹사이트용 완전한 HTML로 감싸 public/ 에 만든다. GitHub Pages가 public/ 을 배포한다."""
import shutil
from pathlib import Path
ROOT = Path(__file__).resolve().parent
SRC, OUT = ROOT / "site", ROOT / "public"
if OUT.exists(): shutil.rmtree(OUT)
(OUT / "data").mkdir(parents=True)
body = (SRC / "index.html").read_text(encoding="utf-8")
head_end = body.index("</style>") + len("</style>")
html = ('<!doctype html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        + body[:head_end] + "\n<style>html,body{margin:0}[hidden]{display:none!important}</style>\n</head>\n<body>\n"
        + body[head_end:] + "\n</body>\n</html>\n")
(OUT / "index.html").write_text(html, encoding="utf-8")
shutil.copy2(SRC / "data" / "latest.json", OUT / "data" / "latest.json")
if (SRC / "data" / "history.json").exists(): shutil.copy2(SRC / "data" / "history.json", OUT / "data" / "history.json")
(OUT / ".nojekyll").write_text("")
print("public/ 만듦")
