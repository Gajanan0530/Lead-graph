"""Scale up claim extraction across many chunks. Safe to stop (Ctrl+C) and run again.

Run:  python scripts/scale_claims.py --sources wc_ch1 wc_ch6 --max-chunks 3     (speed test)
      python scripts/scale_claims.py --sources wc_ch1 wc_ch6                     (keep going)

Results go into the "all" dataset (e3_all_claims.json, e3_all_chunks.json, e3_all_marks.json),
which starts as a copy of your reviewed E3 data, so your hand marks stay valid.
Chunks are processed in a fixed random order, so stopping early still gives a fair sample.
"""
import argparse
import json
import os
import random
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2_ner import OUT_DIR, RAW_DIR, make_chunks, read_blocks
from e3_claims import ClaimList, ask_model, norm
from e3_v2 import check_claim

DEFAULT_MODEL = "qwen2.5:7b"


def atomic_write(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    os.replace(tmp, path)  # never leaves a half-written file behind


def init_all():
    """First run: start the 'all' dataset from the reviewed E3 data."""
    for kind in ("claims", "chunks", "marks"):
        target, source = OUT_DIR / f"e3_all_{kind}.json", OUT_DIR / f"e3_wc_ch6_{kind}.json"
        if not target.exists():
            if not source.exists():
                raise SystemExit(f"Missing {source.name}; run the E3 steps first.")
            shutil.copy(source, target)
            print(f"Started {target.name} from {source.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--sources", nargs="+", default=["wc_ch1", "wc_ch6"])
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-chunks", type=int, default=0, help="stop after this many NEW chunks (0 = no limit)")
    args = parser.parse_args()

    init_all()
    claims_path, chunks_path = OUT_DIR / "e3_all_claims.json", OUT_DIR / "e3_all_chunks.json"
    claims = json.loads(claims_path.read_text(encoding="utf-8"))
    chunk_store = json.loads(chunks_path.read_text(encoding="utf-8"))

    todo = []
    for source in args.sources:
        path = RAW_DIR / f"{source}.txt"
        if not path.exists():
            print(f"Skipping {source}: {path.name} not found")
            continue
        for chunk in make_chunks(read_blocks(path), source):
            if len(chunk["text"].split()) >= 80 and chunk["chunk_id"] not in chunk_store:
                todo.append(chunk)
    random.Random(11).shuffle(todo)  # fixed order: any stopping point is a fair sample
    if args.max_chunks:
        todo = todo[:args.max_chunks]
    print(f"{len(chunk_store)} chunks already done; {len(todo)} to process in this run; model {args.model}")
    if not todo:
        return

    schema = ClaimList.model_json_schema()
    times, added, started = [], 0, time.time()
    try:
        for n, chunk in enumerate(todo, 1):
            t0 = time.time()
            try:
                raw = ask_model(args.model, chunk["text"], schema)
            except Exception as error:
                print(f"\nCould not talk to the model: {error}\nIs Ollama running? Progress so far is saved; run again to continue.")
                break
            try:
                found = [c.model_dump() for c in ClaimList.model_validate_json(raw).claims]
            except Exception:
                found = []
            seen = set()
            for claim in found:
                key = (norm(claim["subject"]), norm(claim["predicate"]), norm(claim["object"]))
                if key in seen:
                    continue
                seen.add(key)
                checks, a_ok, stance = check_claim(claim, chunk["text"])
                claims.append({"chunk_id": chunk["chunk_id"], **claim, "checks": checks,
                               "attribution_ok": a_ok, "stance": stance, "model": args.model})
                added += 1
            chunk_store[chunk["chunk_id"]] = chunk["text"]
            atomic_write(claims_path, claims)      # save after EVERY chunk
            atomic_write(chunks_path, chunk_store)
            times.append(time.time() - t0)
            recent = times[-10:]
            eta = (len(todo) - n) * sum(recent) / len(recent)
            print(f"  [{n}/{len(todo)}] {chunk['chunk_id']}: {len(found)} claims, {times[-1]:.0f} s "
                  f"(avg {sum(recent) / len(recent):.0f} s; about {eta / 60:.0f} min left)")
    except KeyboardInterrupt:
        print("\nStopped by you. Everything finished so far is saved.")

    grounded = sum(c["checks"]["grounded"] for c in claims)
    print(f"\nThis run: {len(times)} chunks, {added} new claims, {(time.time() - started) / 60:.1f} min.")
    print(f"Dataset now: {len(chunk_store)} chunks, {len(claims)} claims, {grounded} pass the automatic checks.")
    print("Next: python scripts\\extract_entities.py --source all   then   python scripts\\build_graph.py --source all")


if __name__ == "__main__":
    main()