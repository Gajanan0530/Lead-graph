"""Build the first persistent Relate graph from our saved claims, chunks and mentions.

Run:  python scripts/build_graph.py
Creates store/lead_graph.rl (a single file; rebuilt from scratch every time).

Graph shape (v0.1):
  (Document)<-[:PART_OF]-(Chunk)<-[:EVIDENCED_BY]-(Claim)
  (Claim)-[:SUBJECT]->(Entity)      who the claim is about
  (Claim)-[:MENTIONS]->(Entity)     other entities named in the claim's object
  (Entity)-[:MENTIONED_IN]->(Chunk) where each entity appears

Honesty rules baked in: claims are 'machine_extracted' (or 'reviewed_faithful' if a human
marked them faithful); claims a human marked unfaithful are left out; names we cannot
resolve safely are flagged needs_review instead of being guessed.
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parent.parent
DERIVED = ROOT / "data" / "derived"
STORE = ROOT / "store" / "lead_graph.rl"

MODEL_LABEL = "qwen2.5:7b"
EXTRACTOR = "e3b-v2"
TITLES = {"mrs", "mr", "ms", "miss", "dr", "superintendent", "deputy", "sheriff", "general", "rabbi",
          "captain", "chief", "officer", "detective", "agent", "special", "patrolman", "premier", "district",
          "attorney", "maj", "gen", "major", "lt", "lieutenant", "col", "colonel", "sgt", "sergeant", "capt",
          "senator", "judge", "governor", "mayor", "commander", "inspector", "reverend", "father", "president",
          "vice", "sen", "rep"}
GENERIC_SINGLE = {"soviet", "american", "russian", "cuban", "mexican", "official", "officials", "agents",
                  "communist", "communists", "president", "secretary", "clerk", "witness", "witnesses",
                  "government", "embassy", "party", "committee", "department"}


def norm_name(text):
    text = text.lower().replace("\u2019", "'")
    text = re.sub(r"'s\b", "", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"^the ", "", text)


def strip_titles(norm):
    """Drop leading titles and any stray footnote numbers inside a name."""
    tokens = norm.split()
    while tokens and tokens[0] in TITLES:
        tokens = tokens[1:]
    return [t for t in tokens if not t.isdigit()]


def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


NEGATION = re.compile(r"\b(no|not|never|none|neither|nor|without|cannot)\b|n't", re.I)


def is_negated(claim):
    """A claim like 'contain no mention' must not be read as a link between its entities."""
    return bool(NEGATION.search(claim["predicate"] + " " + " ".join(claim["object"].split()[:3])))


def initial_ok(x, y):
    """Two name parts match if equal, or one is the initial of the other ('m' and 'marrion')."""
    return x == y or (len(x) == 1 and y.startswith(x)) or (len(y) == 1 and x.startswith(y))


def name_compatible(a, b):
    ta, tb = a.split(), b.split()
    if ta[-1] != tb[-1] or not initial_ok(ta[0], tb[0]):
        return False
    return all(any(initial_ok(x, y) for y in tb[1:-1]) for x in ta[1:-1])


def resolve_entities(mentions, aliases):
    """Turn raw mentions into canonical entities. Returns (entities, alias_index)."""
    entities = {}  # key -> dict

    def get(key, display):
        if key not in entities:
            entities[key] = {"name": display, "types": Counter(), "aliases": set(), "chunks": set(),
                             "needs_review": False, "note": ""}
        return entities[key]

    # Pass 1: clean mentions.
    cleaned = []  # (mention, key, display, forced)
    for m in mentions:
        raw = norm_name(m["text"])
        if raw in aliases:
            canonical = aliases[raw]
            cleaned.append((m, norm_name(canonical), canonical, True))
            continue
        if m["label"] == "person" and (" and " in f" {raw} " or "&" in m["text"]):
            continue  # two people in one mention, e.g. "Ruth and Michael Paine"
        tokens = strip_titles(raw)
        if not tokens or len(" ".join(tokens)) < 3:
            continue
        display_tokens = [t for t in " ".join(m["text"].split()).split() if not t.strip(".,;:").isdigit()]
        while display_tokens and norm_name(display_tokens[0]) in TITLES:
            display_tokens = display_tokens[1:]
        display = " ".join(display_tokens)
        if not display[:1].isupper():
            continue  # names are capitalised; this drops phrases like "major powers"
        if len(tokens) == 1 and tokens[0] in GENERIC_SINGLE:
            continue
        cleaned.append((m, " ".join(tokens), display, False))

    forced_keys = {key for (m, key, disp, forced) in cleaned if forced}
    full_person_keys = {key for (m, key, disp, forced) in cleaned
                        if m["label"] == "person" and len(key.split()) >= 2}

    # Merge spelling variants of one person ("lee h oswald" -> "lee harvey oswald").
    merge = {}
    for a in full_person_keys:
        if a in forced_keys:
            continue  # a curated name never gets merged away
        fuller = [b for b in full_person_keys if b != a and len(b) > len(a) and name_compatible(a, b)]
        if len(fuller) == 1:
            merge[a] = fuller[0]

    def canon(key):
        seen = set()
        while key in merge and key not in seen:
            seen.add(key)
            key = merge[key]
        return key

    surname_map, key_chunks = defaultdict(set), defaultdict(set)
    for key in {canon(k) for k in full_person_keys}:
        surname_map[key.split()[-1]].add(key)
    for m, key, display, forced in cleaned:
        if m["label"] == "person" and len(key.split()) >= 2:
            key_chunks[canon(key)].add(m["chunk_id"])

    # Pass 2: build entities.
    for m, key, display, forced in cleaned:
        if not forced and m["label"] == "person":
            if len(key.split()) >= 2:
                if canon(key) != key:
                    key, display = canon(key), None
            else:
                candidates = surname_map.get(key, set())
                local = {k for k in candidates if m["chunk_id"] in key_chunks[k]}
                if len(local) == 1:
                    key, display = next(iter(local)), None
                elif len(candidates) == 1:
                    key, display = next(iter(candidates)), None
                elif len(candidates) > 1:
                    ent = get(key, display)
                    ent["needs_review"], ent["note"] = True, "ambiguous surname: " + ", ".join(sorted(candidates))
        ent = get(key, display or key.title())
        if display and ent["name"] == key.title() and not forced:
            ent["name"] = display
        ent["types"][m["label"]] += 1
        ent["aliases"].add(m["text"].strip())
        ent["chunks"].add(m["chunk_id"])

    # show each entity under its fullest spelling that exactly matches its key
    for key, ent in entities.items():
        exact = [a for a in ent["aliases"] if norm_name(a) == key]
        if exact:
            ent["name"] = max(exact, key=len)
    # canonical names from the alias file should show their proper form
    for alias_text, canonical in aliases.items():
        key = norm_name(canonical)
        if key in entities:
            entities[key]["name"] = canonical

    alias_index = {}
    for key, ent in entities.items():
        alias_index[key] = key
        for a in ent["aliases"]:
            alias_index.setdefault(norm_name(a), key)
    for alias_text, canonical in aliases.items():
        if norm_name(canonical) in entities:
            alias_index[alias_text] = norm_name(canonical)
    return entities, alias_index


def find_entity_keys(text_norm, alias_index):
    """Find known entity names inside a text. Longest names win, and matched text is masked,
    so 'oswald' is NOT matched inside 'marina oswald'."""
    text = " " + text_norm + " "
    found = []
    for alias in sorted(alias_index, key=len, reverse=True):
        if len(alias) < 4 or (" " not in alias and alias in {"committee", "commission", "department",
                "office", "service", "agency", "bureau", "board", "council", "office", "secretary"}):
            continue
        pattern = f" {alias} "
        start = text.find(pattern)
        while start != -1:
            key = alias_index[alias]
            if key not in found:
                found.append(key)
            text = text[:start + 1] + "_" * len(alias) + text[start + 1 + len(alias):]
            start = text.find(pattern)
    return found


def link_claim(claim, alias_index):
    """Returns (subject_keys, object_keys). A subject may name several entities ('Pizzo and Wilson')."""
    n = norm_name(claim["subject"])
    tokens = strip_titles(n)
    subject_keys = []
    for candidate in (n, " ".join(tokens)):
        if candidate in alias_index:
            subject_keys = [alias_index[candidate]]
            break
    if not subject_keys:
        subject_keys = find_entity_keys(n, alias_index)
    found = [k for k in find_entity_keys(norm_name(claim["object"]), alias_index) if k not in subject_keys]
    return subject_keys, sorted(found)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--source", default="wc_ch6")
    args = parser.parse_args()

    claims = json.loads((DERIVED / f"e3_{args.source}_claims.json").read_text(encoding="utf-8"))
    chunks = json.loads((DERIVED / f"e3_{args.source}_chunks.json").read_text(encoding="utf-8"))
    marks = json.loads((DERIVED / f"e3_{args.source}_marks.json").read_text(encoding="utf-8"))
    mentions = json.loads((DERIVED / f"mentions_{args.source}.json").read_text(encoding="utf-8"))
    sources = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    alias_path = ROOT / "data" / "aliases.json"
    aliases = {norm_name(k): v for k, v in json.loads(alias_path.read_text(encoding="utf-8")).items()
               if not k.startswith("_")} if alias_path.exists() else {}

    entities, alias_index = resolve_entities(mentions, aliases)

    kept = []
    for i, c in enumerate(claims):
        if not c["checks"]["grounded"]:
            continue
        mark = marks.get(str(i))
        if mark == 0:
            continue  # a human said this claim is not faithful
        kept.append((i, c, "reviewed_faithful" if mark == 1 else "machine_extracted"))

    STORE.parent.mkdir(parents=True, exist_ok=True)
    if STORE.exists():
        STORE.unlink()
    with relate.connect(str(STORE)) as conn:
        for q in [
            "CREATE CONSTRAINT document_id IF NOT EXISTS FOR (n:Document) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (n:Chunk) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT claim_id IF NOT EXISTS FOR (n:Claim) REQUIRE n.id IS UNIQUE",
            "CREATE FULLTEXT INDEX claim_quote_text IF NOT EXISTS FOR (n:Claim) ON EACH [n.quote]",
            "CREATE FULLTEXT INDEX chunk_text_index IF NOT EXISTS FOR (n:Chunk) ON EACH [n.text]",
        ]:
            conn.execute(q)

        conn.execute("UNWIND $rows AS r MERGE (d:Document {id: r.id}) "
                     "SET d.title = r.title, d.url = r.url, d.sha256 = r.sha256, d.words = r.words, "
                     "d.fetched_at_utc = r.fetched_at_utc",
                     {"rows": [{"id": s["id"], "title": s["title"], "url": s["url"], "sha256": s["sha256"],
                                "words": s["words"], "fetched_at_utc": s["fetched_at_utc"]} for s in sources]})

        chunk_rows = [{"id": cid, "text": text, "doc": cid.rsplit("-", 1)[0]} for cid, text in chunks.items()]
        conn.execute("UNWIND $rows AS r MERGE (c:Chunk {id: r.id}) SET c.text = r.text, c.document_id = r.doc", {"rows": chunk_rows})
        conn.execute("UNWIND $rows AS r MATCH (c:Chunk {id: r.id}), (d:Document {id: r.doc}) MERGE (c)-[:PART_OF]->(d)", {"rows": chunk_rows})

        ent_rows, mention_rows = [], []
        for key, e in entities.items():
            eid = slug(key)
            ent_rows.append({"id": eid, "name": e["name"], "type": e["types"].most_common(1)[0][0],
                             "aliases": sorted(e["aliases"]), "needs_review": e["needs_review"], "note": e["note"],
                             "mention_count": len(e["chunks"])})
            mention_rows += [{"e": eid, "c": ch} for ch in sorted(e["chunks"]) if ch in chunks]
        conn.execute("UNWIND $rows AS r MERGE (e:Entity {id: r.id}) SET e.name = r.name, e.type = r.type, "
                     "e.aliases = r.aliases, e.needs_review = r.needs_review, e.note = r.note, "
                     "e.chunk_count = r.mention_count", {"rows": ent_rows})
        conn.execute("UNWIND $rows AS r MATCH (e:Entity {id: r.e}), (c:Chunk {id: r.c}) MERGE (e)-[:MENTIONED_IN]->(c)", {"rows": mention_rows})

        claim_rows, subj_rows, ment_rows, ev_rows = [], [], [], []
        linked_subject = 0
        for i, c, status in kept:
            cid = f"claim_{i:03d}"
            attribution = c["attributed_to"].strip() if c.get("attribution_ok", True) else ""
            claim_rows.append({"id": cid, "predicate": c["predicate"], "subject_text": c["subject"],
                               "object_text": c["object"], "quote": c["evidence"].strip("\"' "),
                               "stance": c["stance"], "status": status, "attributed_to": attribution,
                               "model": MODEL_LABEL, "extractor": EXTRACTOR,
                               "negated": is_negated(c)})
            ev_rows.append({"claim": cid, "chunk": c["chunk_id"]})
            subject_keys, object_keys = link_claim(c, alias_index)
            if subject_keys:
                linked_subject += 1
                subj_rows += [{"claim": cid, "entity": slug(k)} for k in subject_keys]
            ment_rows += [{"claim": cid, "entity": slug(k)} for k in object_keys]
        conn.execute("UNWIND $rows AS r MERGE (c:Claim {id: r.id}) SET c.predicate = r.predicate, "
                     "c.subject_text = r.subject_text, c.object_text = r.object_text, c.quote = r.quote, "
                     "c.stance = r.stance, c.status = r.status, c.attributed_to = r.attributed_to, "
                     "c.model = r.model, c.extractor = r.extractor, c.negated = r.negated", {"rows": claim_rows})
        conn.execute("UNWIND $rows AS r MATCH (c:Claim {id: r.claim}), (k:Chunk {id: r.chunk}) MERGE (c)-[:EVIDENCED_BY]->(k)", {"rows": ev_rows})
        conn.execute("UNWIND $rows AS r MATCH (c:Claim {id: r.claim}), (e:Entity {id: r.entity}) MERGE (c)-[:SUBJECT]->(e)", {"rows": subj_rows})
        conn.execute("UNWIND $rows AS r MATCH (c:Claim {id: r.claim}), (e:Entity {id: r.entity}) MERGE (c)-[:MENTIONS]->(e)", {"rows": ment_rows})

        def count(q):
            return next(iter(conn.execute(q)))["n"]
        print(f"Built {STORE}")
        print(f"  Documents {count('MATCH (n:Document) RETURN count(n) AS n')}, "
              f"Chunks {count('MATCH (n:Chunk) RETURN count(n) AS n')}, "
              f"Entities {count('MATCH (n:Entity) RETURN count(n) AS n')}, "
              f"Claims {count('MATCH (n:Claim) RETURN count(n) AS n')}")
        print(f"  Claim links: {len(subj_rows)} SUBJECT, {len(ment_rows)} MENTIONS "
              f"({linked_subject}/{len(kept)} claims have a resolved subject)")
        skipped = len([1 for i, c in enumerate(claims) if c["checks"]["grounded"] and marks.get(str(i)) == 0])
        print(f"  Left out: {len(claims) - len(kept) - skipped} claims failing checks, {skipped} marked unfaithful")

        print(f"  Negated claims (kept out of default leads): {sum(r['negated'] for r in claim_rows)}")
        types = Counter(r["type"] for r in ent_rows)
        print(f"  Entity types: {dict(types)}")
        review = [r for r in ent_rows if r["needs_review"]]
        if review:
            print("  Needs review (ambiguous names):", "; ".join(f"{r['name']} [{r['note']}]" for r in review))
        print("  Most mentioned entities:", ", ".join(
            f"{r['name']} ({r['mention_count']})" for r in sorted(ent_rows, key=lambda r: -r['mention_count'])[:10]))
        unlinked = [c["subject"] for i, c, s in kept if not link_claim(c, alias_index)[0]][:8]
        if unlinked:
            print("  Claim subjects not linked to an entity (examples):", "; ".join(unlinked))


if __name__ == "__main__":
    main()