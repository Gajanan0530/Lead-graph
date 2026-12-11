"""Download HSCA report pages (same site/format as fetch_sources.py) and add them to the
existing provenance manifest without overwriting the Warren Commission entries.
"""
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE = "https://www.archives.gov/research/jfk/select-committee-report/"
SOURCES = [
    {"id": "hsca_summary", "title": "HSCA Report, Summary of Findings and Recommendations", "url": BASE + "summary.html"},
    {"id": "hsca_intro", "title": "HSCA Report, Introduction", "url": BASE + "intro.html"},
    {"id": "hsca_1d", "title": "HSCA Report, I.D: Agency and department performance", "url": BASE + "part-1d.html"},
    {"id": "hsca_rec", "title": "HSCA Report, III: Recommendations", "url": BASE + "part-3-recommendations.html"},
]

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
MANIFEST = ROOT / "data" / "sources.json"
HEADERS = {"User-Agent": "lead-graph-hackathon/0.1 (student project; few polite requests)"}
STOP_MARKER = "This page was last reviewed"
SKIP_PREFIX = "The National Archives is conducting a review"
BLOCK_TAGS = ["p", "li", "h2", "h3", "h4", "blockquote", "td", "th"]


def clean(text):
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def extract_main_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    h1 = soup.find("h1")
    if h1 is None:
        raise ValueError("Could not find the page title (h1).")
    lines = [clean(h1.get_text(" "))]
    for element in h1.find_all_next(BLOCK_TAGS):
        text = clean(element.get_text(" "))
        if not text or text.startswith(STOP_MARKER) or text == lines[-1]:
            if text.startswith(STOP_MARKER):
                break
            continue
        if text.startswith(SKIP_PREFIX):
            continue
        lines.append(text)
    return "\n".join(lines)


def main():
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else []
    existing_ids = {m["id"] for m in manifest}
    for source in SOURCES:
        if source["id"] in existing_ids:
            print(f"Skipping {source['id']}: already fetched")
            continue
        print(f"Fetching {source['id']} ...")
        response = requests.get(source["url"], headers=HEADERS, timeout=30)
        response.raise_for_status()
        response.encoding = "utf-8"
        text = extract_main_text(response.text)
        (RAW_DIR / f"{source['id']}.txt").write_text(text, encoding="utf-8")
        manifest.append({
            "id": source["id"], "title": source["title"], "url": source["url"],
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "characters": len(text), "words": len(text.split()),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })
        print(f"  saved: {len(text.split())} words")
        time.sleep(2)
    MANIFEST.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Manifest now has", len(manifest), "sources.")


if __name__ == "__main__":
    main()