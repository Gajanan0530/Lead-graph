"""Find explainable leads in the graph: how are two entities connected, and what is the evidence?

Run:
  python scripts/leads.py "Marina Oswald" "Jack Ruby"     -> shortest evidence-backed connection
  python scripts/leads.py "Lee Harvey Oswald"              -> everyone directly connected to him

A lead is a pointer to documents worth reading. It is NOT a conclusion.
"""
import argparse
import sys
import textwrap
from pathlib import Path

import relate

STORE = Path(__file__).resolve().parent.parent / "store" / "lead_graph.rl"


def rows(conn, query, params=None):
    return list(conn.execute(query, params or {}))


def find_entity(conn, text):
    found = rows(conn, "MATCH (e:Entity) WHERE toLower(e.name) CONTAINS toLower($q) "
                       "RETURN e.id AS id, e.name AS name, e.type AS type, e.chunk_count AS n "
                       "ORDER BY n DESC", {"q": text})
    if not found:
        print(f"No entity matches '{text}'. Try part of the name, e.g. 'Oswald'.")
        sys.exit(1)
    if len(found) > 1:
        print(f"'{text}' matches several entities; using the most mentioned: " +
              ", ".join(f"{r['name']} ({r['n']})" for r in found[:5]))
    return found[0]["id"], found[0]["name"]


OPTS = {"strict": False, "include_negated": False}


def claim_filter():
    parts = []
    if not OPTS["include_negated"]:
        parts.append("coalesce(c.negated, false) = false")
    if OPTS["strict"]:
        parts.append("c.stance <> 'hedged'")
    return (" AND " + " AND ".join(parts)) if parts else ""


def claim_details(conn, claim_id):
    r = rows(conn,
             "MATCH (c:Claim {id: $id})-[:EVIDENCED_BY]->(k:Chunk)-[:PART_OF]->(d:Document) "
             "RETURN c.subject_text AS s, c.predicate AS p, c.object_text AS o, c.quote AS quote, "
             "c.stance AS stance, c.status AS status, c.attributed_to AS who, c.negated AS negated, "
             "k.id AS chunk, d.title AS doc, d.url AS url", {"id": claim_id})
    return r[0]


def show_claim(conn, claim_id, indent="   "):
    c = claim_details(conn, claim_id)
    print(f"{indent}claim: {c['s']} | {c['p']} | {c['o']}")
    flags = f"stance: {c['stance']}; status: {c['status']}" + (f"; says: {c['who']}" if c["who"] else "")
    if c["negated"]:
        flags += "; NEGATED (says something did NOT happen)"
    if c["stance"] == "hedged":
        flags += "; HEDGED (reported, not established)"
    print(f"{indent}       ({flags})")
    print(textwrap.fill(f"quote: \"{c['quote']}\"", 96, initial_indent=indent + "       ",
                        subsequent_indent=indent + "       "))
    print(f"{indent}       source: {c['doc']}  [{c['chunk']}]")
    print(f"{indent}       {c['url']}")


def explore(conn, entity_id, name):
    result = rows(conn,
                  "MATCH (a:Entity {id: $a})<-[:SUBJECT|MENTIONS]-(c:Claim)-[:SUBJECT|MENTIONS]->(x:Entity) "
                  "WHERE x.id <> $a" + claim_filter() + " "
                  "RETURN x.name AS name, x.type AS type, collect(DISTINCT c.id) AS claims "
                  "ORDER BY size(collect(DISTINCT c.id)) DESC", {"a": entity_id})
    if not result:
        print(f"No claim-backed connections found for {name} (with the current filters).")
        return
    print(f"\nEntities connected to {name} through at least one claim ({len(result)}):")
    for r in result:
        print(f"\n- {r['name']} ({r['type']}): {len(r['claims'])} claim(s)")
        show_claim(conn, r["claims"][0])


def claim_degree(conn, entity_id):
    r = rows(conn, "MATCH (e:Entity {id: $id})<-[:SUBJECT|MENTIONS]-(c:Claim) RETURN count(DISTINCT c) AS n", {"id": entity_id})
    return r[0]["n"]


def connect(conn, a_id, a_name, b_id, b_name, max_hops, avoid_ids):
    paths = rows(conn,
                 f"MATCH p = SHORTEST 60 (a:Entity {{id: $a}})-[:SUBJECT|MENTIONS*..{max_hops}]-(b:Entity {{id: $b}}) "
                 "RETURN [n IN nodes(p) | n.id] AS ids, [n IN nodes(p) | labels(n)[0]] AS kinds, "
                 "[n IN nodes(p) | CASE WHEN n:Claim THEN coalesce(n.negated, false) ELSE false END] AS negs, "
                 "[n IN nodes(p) | CASE WHEN n:Claim THEN n.stance ELSE '' END] AS stances",
                 {"a": a_id, "b": b_id})
    if not paths:
        return False
    chosen, filtered_out = None, 0
    for p in paths:
        inner = {i for i, k in zip(p["ids"], p["kinds"]) if k == "Entity" and i not in (a_id, b_id)}
        bad = any(k == "Claim" and ((neg and not OPTS["include_negated"]) or (OPTS["strict"] and st == "hedged"))
                  for k, neg, st in zip(p["kinds"], p["negs"], p["stances"]))
        if inner & avoid_ids or bad:
            filtered_out += 1
            continue
        chosen = p
        break
    if chosen is None:
        print("\nConnections exist, but every one passes through an avoided entity, a negated claim, "
              "or (with --strict) a hedged claim. Relax --avoid, --strict or add --include-negated.")
        return True
    ids, kinds = chosen["ids"], chosen["kinds"]
    claims = [i for i, k in zip(ids, kinds) if k == "Claim"]
    print(f"\nConnection: {a_name}  ->  {b_name}   ({len(claims)} claim(s) on the path)")
    for i, k in zip(ids, kinds):
        if k == "Entity":
            nm = rows(conn, "MATCH (e:Entity {id: $id}) RETURN e.name AS n", {"id": i})[0]["n"]
            degree = claim_degree(conn, i)
            hub = f"   <- appears in {degree} claims; use --avoid \"{nm}\" to look for other routes" \
                if degree >= 5 and i not in (a_id, b_id) else ""
            print(f"\n  [{nm}]{hub}")
        else:
            show_claim(conn, i)
    return True


def co_mentioned(conn, a_id, a_name, b_id, b_name):
    shared = rows(conn,
                  "MATCH (a:Entity {id: $a})-[:MENTIONED_IN]->(k:Chunk)<-[:MENTIONED_IN]-(b:Entity {id: $b}) "
                  "RETURN k.id AS chunk, k.text AS text", {"a": a_id, "b": b_id})
    if not shared:
        print(f"\nNo evidence-backed connection between {a_name} and {b_name} in this graph yet.")
        return
    print(f"\nWeaker lead: {a_name} and {b_name} are named in the same passage ({len(shared)} passage(s)).")
    print("This only means they appear near each other; it does not say how they are related.")
    for r in shared[:2]:
        print(textwrap.fill(f"[{r['chunk']}] {r['text']}", 96, initial_indent="   ", subsequent_indent="   "))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("first")
    parser.add_argument("second", nargs="?")
    parser.add_argument("--max-hops", type=int, default=8)
    parser.add_argument("--avoid", action="append", default=[], help="route around this entity (repeatable)")
    parser.add_argument("--strict", action="store_true", help="ignore hedged claims")
    parser.add_argument("--include-negated", action="store_true", help="also use claims saying something did NOT happen")
    args = parser.parse_args()
    OPTS["strict"], OPTS["include_negated"] = args.strict, args.include_negated

    with relate.connect(str(STORE), read_only=True) as conn:
        a_id, a_name = find_entity(conn, args.first)
        if not args.second:
            explore(conn, a_id, a_name)
            return
        b_id, b_name = find_entity(conn, args.second)
        avoid_ids = {find_entity(conn, a)[0] for a in args.avoid}
        if not connect(conn, a_id, a_name, b_id, b_name, args.max_hops, avoid_ids):
            co_mentioned(conn, a_id, a_name, b_id, b_name)
        print("\nReminder: a lead points to documents worth reading; it is not a conclusion.")


if __name__ == "__main__":
    main()