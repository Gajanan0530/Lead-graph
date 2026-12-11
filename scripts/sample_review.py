"""Review a RANDOM SAMPLE of the extracted claims to estimate how faithful the whole set is.

Run:  python scripts/sample_review.py            (default: 40 claims, resumable)
      python scripts/sample_review.py --n 60     (a bigger sample, if you want)

Why a random sample: we cannot hand-check ~1,500 claims, but 40 random ones give an honest
estimate with a stated margin of error. Hedged claims deserve extra suspicion.
"""
import argparse
import json
import math
import random
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "derived"


def wilson(k, n, z=1.96):
    """95% confidence interval for a proportion k/n."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return centre - half, centre + half


def save(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--source", default="all")
    parser.add_argument("--n", type=int, default=40)
    parser.add_argument("--seed", type=int, default=5)
    parser.add_argument("--prefix", default=None, help="only sample claims whose chunk_id starts with this")
    args = parser.parse_args()

    claims = json.loads((OUT_DIR / f"e3_{args.source}_claims.json").read_text(encoding="utf-8"))
    texts = json.loads((OUT_DIR / f"e3_{args.source}_chunks.json").read_text(encoding="utf-8"))
    marks_path = OUT_DIR / f"e3_{args.source}_marks.json"
    marks = json.loads(marks_path.read_text(encoding="utf-8")) if marks_path.exists() else {}
    state_path = OUT_DIR / f"e3_{args.source}_sample.json"

    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        print(f"Resuming your sample of {len(state['indices'])} claims.")
    else:
        pool = [i for i, c in enumerate(claims) if c["checks"]["grounded"] and str(i) not in marks
               and (args.prefix is None or c["chunk_id"].startswith(args.prefix))]
        picked = sorted(random.Random(args.seed).sample(pool, min(args.n, len(pool))))
        state = {"seed": args.seed, "pool_size": len(pool), "indices": picked, "done": {}}
        save(state_path, state)
        print(f"Drew a random sample of {len(picked)} claims from {len(pool)} not yet reviewed.")

    by_chunk = {}
    for i in state["indices"]:
        by_chunk.setdefault(claims[i]["chunk_id"], []).append(i)
    chunk_ids = list(by_chunk)
    for number, chunk_id in enumerate(chunk_ids, 1):
        indices = [i for i in by_chunk[chunk_id] if str(i) not in state["done"]]
        if not indices:
            continue
        print("\n" + "=" * 100)
        print(f"Chunk {number} of {len(chunk_ids)}   ({chunk_id})   [{len(indices)} claims to check]")
        print("=" * 100)
        print(textwrap.fill(texts[chunk_id], 100))
        print()
        for k, i in enumerate(indices, 1):
            c = claims[i]
            who = f"  [says: {c['attributed_to']}]" if c["attributed_to"].strip() and c.get("attribution_ok", True) else ""
            print(f"{k:>3}. ({c['stance']})  {c['subject']}  |  {c['predicate']}  |  {c['object']}{who}")
            print(f"       quote: \"{c['evidence'].strip(chr(34) + ' ')}\"")
        print()
        while True:
            answer = input("Numbers of claims that are NOT faithful (space-separated), Enter = all faithful, q = save & quit: ").strip().lower()
            if answer == "q":
                print("Saved. Run this command again to continue.")
                return
            try:
                bad = {int(x) for x in answer.replace(",", " ").split()}
            except ValueError:
                print("  Please type numbers only, like: 2 5")
                continue
            if any(b < 1 or b > len(indices) for b in bad):
                print(f"  Numbers must be between 1 and {len(indices)}.")
                continue
            break
        for k, i in enumerate(indices, 1):
            mark = 0 if k in bad else 1
            state["done"][str(i)] = mark
            marks[str(i)] = mark
        save(state_path, state)
        save(marks_path, marks)

    done = state["done"]
    n = len(done)
    k = sum(done.values())
    lo, hi = wilson(k, n)
    print("\n" + "=" * 60)
    print(f"Random sample result: {k}/{n} faithful = {k / n:.0%}   (95% confidence range {lo:.0%} to {hi:.0%})")
    by_stance = {}
    for i, mark in done.items():
        s = claims[int(i)]["stance"]
        by_stance.setdefault(s, [0, 0])
        by_stance[s][0] += mark
        by_stance[s][1] += 1
    for stance, (ok, total) in sorted(by_stance.items()):
        print(f"  {stance:<11} {ok}/{total} faithful")
    print(f"Claims in the dataset that pass the automatic checks: {sum(c['checks']['grounded'] for c in claims)}")
    print("Report this as: 'estimated from a random sample of "
          f"{n} claims reviewed by one person; range {lo:.0%} to {hi:.0%}'.")


if __name__ == "__main__":
    main()