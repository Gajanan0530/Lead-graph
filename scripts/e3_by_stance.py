"""Break the E3 review result down by stance, to see where the errors live.

Run:  python scripts/e3_by_stance.py
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "derived"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="wc_ch6")
    args = parser.parse_args()
    claims = json.loads((OUT_DIR / f"e3_{args.source}_claims.json").read_text(encoding="utf-8"))
    marks = json.loads((OUT_DIR / f"e3_{args.source}_marks.json").read_text(encoding="utf-8"))

    table = defaultdict(lambda: [0, 0])  # stance -> [faithful, unfaithful]
    for i, c in enumerate(claims):
        if c["checks"]["grounded"] and str(i) in marks:
            table[c["stance"]][0 if marks[str(i)] == 1 else 1] += 1

    print("Kept and reviewed claims, by stance:")
    total_ok = total_bad = 0
    for stance in ("narrative", "attributed", "hedged"):
        ok, bad = table[stance]
        total_ok, total_bad = total_ok + ok, total_bad + bad
        n = ok + bad
        rate = f"{ok / n:.0%}" if n else "n/a"
        print(f"  {stance:<11} {n:>3} claims   faithful {ok:>3}   unfaithful {bad:>3}   ({rate} faithful)")
    print(f"  {'all':<11} {total_ok + total_bad:>3} claims   faithful {total_ok:>3}   unfaithful {total_bad:>3}")

    plain_ok, plain_bad = (table["narrative"][0] + table["attributed"][0],
                           table["narrative"][1] + table["attributed"][1])
    if plain_ok + plain_bad:
        print(f"\nIf hedged claims are always shown with a 'hedged' badge and kept out of verified results,")
        print(f"the remaining narrative+attributed claims are {plain_ok / (plain_ok + plain_bad):.0%} faithful "
              f"({plain_ok}/{plain_ok + plain_bad}).")


if __name__ == "__main__":
    main()