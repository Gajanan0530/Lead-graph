"""Find people, organizations and places in the chunks that E3 used, for the graph.

Run:  python scripts/extract_entities.py
Writes data/derived/mentions_<source>.json
"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2_ner import MODEL_NAME, OUT_DIR  # same model as experiment E2

LABELS = ["person", "organization", "government agency", "location"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="wc_ch6")
    parser.add_argument("--threshold", type=float, default=0.5)
    args = parser.parse_args()

    chunks = json.loads((OUT_DIR / f"e3_{args.source}_chunks.json").read_text(encoding="utf-8"))
    from gliner import GLiNER
    print(f"Loading {MODEL_NAME} ...")
    model = GLiNER.from_pretrained(MODEL_NAME)

    mentions, started = [], time.time()
    for n, (chunk_id, text) in enumerate(chunks.items(), 1):
        for e in model.predict_entities(text, LABELS, threshold=args.threshold):
            label = "organization" if e["label"] == "government agency" else e["label"]
            mentions.append({"chunk_id": chunk_id, "text": e["text"], "label": label,
                             "score": round(float(e["score"]), 3)})
        if n % 5 == 0 or n == len(chunks):
            print(f"  {n}/{len(chunks)} chunks")

    out = OUT_DIR / f"mentions_{args.source}.json"
    out.write_text(json.dumps(mentions, indent=2), encoding="utf-8")
    counts = Counter(m["label"] for m in mentions)
    print(f"{len(mentions)} mentions in {time.time() - started:.0f} s: {dict(counts)}")
    print("Wrote", out)


if __name__ == "__main__":
    main()