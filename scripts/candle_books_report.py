#!/usr/bin/env python3
"""One self-contained HTML page from candle_books_figures.py's JSON. Title, headline and texts come from a JSON {title, search, head, lead, agree, method} (HTML allowed in lead, agree and method).

usage: candle_books_report.py --figures figures.json --text text.json --out report.html"""
import argparse
import html
import json
import os

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--figures", required=True)
ap.add_argument("--text", required=True)
ap.add_argument("--out", required=True)
a = ap.parse_args()
page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "candle_books_page.html")).read()
text = json.load(open(a.text))
for key in ("title", "search", "head"):
    page = page.replace(f"__{key.upper()}__", html.escape(text[key], quote=True))
for key in ("lead", "agree", "method"):
    page = page.replace(f"__{key.upper()}__", text[key])
page = page.replace("__DATA__", json.dumps(json.load(open(a.figures)), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/"))
with open(a.out, "w") as fh:
    fh.write(page)
print(a.out, round(len(page) / 1e6, 2), "MB")
