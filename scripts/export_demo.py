"""Export a static, self-contained HTML demo from the Relate graph. No server, no Relate
install needed to view it: open the file in any browser.

Run:  python scripts/export_demo.py
Writes demo/index.html
"""
import argparse
import json
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "lead_graph.rl"
OUT = ROOT / "demo" / "index.html"
TOP_N = 25  # how many of the most-mentioned entities to feature


def rows(conn, q, p=None):
    return list(conn.execute(q, p or {}))


def export_data(conn, top_n):
    top = rows(conn, "MATCH (e:Entity) RETURN e.id AS id, e.name AS name, e.type AS type, "
                     "e.chunk_count AS n ORDER BY n DESC LIMIT $k", {"k": top_n})
    entities = {r["id"]: {"name": r["name"], "type": r["type"]} for r in top}
    links = []
    for r in top:
        found = rows(conn,
                     "MATCH (a:Entity {id: $a})<-[:SUBJECT|MENTIONS]-(c:Claim)-[:SUBJECT|MENTIONS]->(x:Entity) "
                     "WHERE x.id <> $a AND coalesce(c.negated, false) = false "
                     "MATCH (c)-[:EVIDENCED_BY]->(k:Chunk)-[:PART_OF]->(d:Document) "
                     "RETURN DISTINCT x.id AS xid, x.name AS xname, x.type AS xtype, "
                     "c.subject_text AS s, c.predicate AS p, c.object_text AS o, c.quote AS quote, "
                     "c.stance AS stance, c.status AS status, d.title AS doc, d.url AS url, k.id AS chunk "
                     "LIMIT 6", {"a": r["id"]})
        for f in found:
            entities.setdefault(f["xid"], {"name": f["xname"], "type": f["xtype"]})
            links.append({
                "a": r["id"], "b": f["xid"],
                "claim": f"{f['s']} | {f['p']} | {f['o']}",
                "quote": f["quote"], "stance": f["stance"], "status": f["status"],
                "doc": f["doc"], "url": f["url"], "chunk": f["chunk"],
            })
    counts = {r["id"]: r["n"] for r in top}
    nodes = [{"id": eid, "name": e["name"], "type": e["type"], "count": counts.get(eid, 1)}
            for eid, e in entities.items()]
    totals = rows(conn, "MATCH (n:Document) RETURN count(n) AS d UNION ALL "
                        "MATCH (n:Chunk) RETURN count(n) AS d UNION ALL "
                        "MATCH (n:Entity) RETURN count(n) AS d UNION ALL "
                        "MATCH (n:Claim) RETURN count(n) AS d")
    doc_n, chunk_n, ent_n, claim_n = (r["d"] for r in totals)
    return {"nodes": nodes, "links": links,
            "stats": {"documents": doc_n, "chunks": chunk_n, "entities": ent_n, "claims": claim_n}}


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lead Graph - demo</title>
<style>
  :root { color-scheme: light dark; --bg:#fff; --fg:#111; --muted:#666; --line:#ccc; --card:#f4f4f4; --accent:#1a5fb4; }
  @media (prefers-color-scheme: dark) { :root { --bg:#15171a; --fg:#eee; --muted:#9aa0a6; --line:#3a3f44; --card:#1f2225; --accent:#6ea8fe; } }
  * { box-sizing: border-box; }
  body { margin:0; font-family: system-ui, sans-serif; background:var(--bg); color:var(--fg); }
  header { padding:16px 20px; border-bottom:1px solid var(--line); }
  header h1 { margin:0 0 4px; font-size:1.2rem; }
  header p { margin:0; color:var(--muted); font-size:0.85rem; }
  .stats { display:flex; gap:16px; margin-top:8px; flex-wrap:wrap; }
  .stats span { background:var(--card); padding:4px 10px; border-radius:999px; font-size:0.8rem; }
  .layout { display:flex; height:calc(100vh - 92px); }
  #graph { flex:2; min-width:0; }
  #panel { flex:1; min-width:280px; max-width:420px; border-left:1px solid var(--line); overflow:auto; padding:14px; }
  svg { width:100%; height:100%; }
  .node circle { fill:var(--accent); stroke:var(--bg); stroke-width:1.5px; cursor:pointer; }
  .node text { font-size:10px; fill:var(--fg); pointer-events:none; }
  .link { stroke:var(--muted); stroke-opacity:0.5; }
  .claim { border:1px solid var(--line); border-radius:8px; padding:10px; margin-bottom:10px; background:var(--card); }
  .claim .tags span { display:inline-block; font-size:0.72rem; padding:1px 6px; border-radius:999px; margin-right:4px; border:1px solid var(--line); }
  .claim blockquote { margin:6px 0; font-style:italic; }
  .claim a { color:var(--accent); font-size:0.8rem; }
  .hint { color:var(--muted); font-size:0.85rem; }
</style>
</head>
<body>
<header>
  <h1>Lead Graph: a demo view</h1>
  <p>Click any entity to see its evidence-backed connections. Every claim links back to its exact source quote.
     This view shows the top __TOP_N__ most-mentioned entities only; the full graph has many more.</p>
  <div class="stats" id="stats"></div>
</header>
<div class="layout">
  <div id="graph"></div>
  <div id="panel"><p class="hint">Click a node in the graph to see its connections and evidence here.</p></div>
</div>
<script>
const DATA = __DATA_JSON__;
</script>
<script>
(function () {
  const statsEl = document.getElementById("stats");
  const s = DATA.stats;
  statsEl.innerHTML = `<span>${s.documents} document(s)</span><span>${s.chunks} passages</span>` +
    `<span>${s.entities} entities (showing top ${DATA.nodes.length})</span><span>${s.claims} claims</span>`;

  const svgNS = "http://www.w3.org/2000/svg";
  const container = document.getElementById("graph");
  const svg = document.createElementNS(svgNS, "svg");
  container.appendChild(svg);

  const nodes = DATA.nodes.map(n => Object.assign({}, n));
  const idToNode = Object.fromEntries(nodes.map(n => [n.id, n]));
  const links = DATA.links.filter(l => idToNode[l.a] && idToNode[l.b]);

  function layout() {
    const w = container.clientWidth || 600, h = container.clientHeight || 600;
    const cx = w / 2, cy = h / 2, r = Math.min(w, h) / 2 - 60;
    nodes.forEach((n, i) => {
      const angle = (2 * Math.PI * i) / nodes.length;
      n.x = cx + r * Math.cos(angle);
      n.y = cy + r * Math.sin(angle);
    });
  }
  layout();
  window.addEventListener("resize", () => { layout(); draw(); });

  function draw() {
    svg.innerHTML = "";
    const g = document.createElementNS(svgNS, "g");
    svg.appendChild(g);
    links.forEach(l => {
      const a = idToNode[l.a], b = idToNode[l.b];
      const line = document.createElementNS(svgNS, "line");
      line.setAttribute("class", "link");
      line.setAttribute("x1", a.x); line.setAttribute("y1", a.y);
      line.setAttribute("x2", b.x); line.setAttribute("y2", b.y);
      g.appendChild(line);
    });
    nodes.forEach(n => {
      const grp = document.createElementNS(svgNS, "g");
      grp.setAttribute("class", "node");
      grp.setAttribute("transform", `translate(${n.x},${n.y})`);
      const circle = document.createElementNS(svgNS, "circle");
      circle.setAttribute("r", Math.min(16, 5 + Math.sqrt(n.count)));
      grp.appendChild(circle);
      const text = document.createElementNS(svgNS, "text");
      text.setAttribute("x", 10); text.setAttribute("y", 4);
      text.textContent = n.name;
      grp.appendChild(text);
      grp.addEventListener("click", () => showEntity(n.id));
      g.appendChild(grp);
    });
  }
  draw();

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }

  function showEntity(id) {
    const node = idToNode[id];
    const related = links.filter(l => l.a === id || l.b === id);
    const panel = document.getElementById("panel");
    if (!related.length) {
      panel.innerHTML = `<h2>${escapeHtml(node.name)}</h2><p class="hint">No connections in this demo's featured set.</p>`;
      return;
    }
    let html = `<h2>${escapeHtml(node.name)}</h2>`;
    related.forEach(l => {
      const otherId = l.a === id ? l.b : l.a;
      const other = idToNode[otherId];
      const tags = [`<span>${escapeHtml(l.stance)}</span>`, `<span>${escapeHtml(l.status)}</span>`];
      html += `<div class="claim">
        <strong>${escapeHtml(other ? other.name : "?")}</strong>
        <div class="tags">${tags.join("")}</div>
        <div>${escapeHtml(l.claim)}</div>
        <blockquote>&ldquo;${escapeHtml(l.quote)}&rdquo;</blockquote>
        <div>${escapeHtml(l.doc)} &middot; <a href="${escapeHtml(l.url)}" target="_blank" rel="noopener">source</a></div>
      </div>`;
    });
    panel.innerHTML = html;
  }
})();
</script>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--top", type=int, default=TOP_N)
    args = parser.parse_args()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with relate.connect(str(STORE), read_only=True) as conn:
        data = export_data(conn, args.top)
    html = TEMPLATE.replace("__DATA_JSON__", json.dumps(data)).replace("__TOP_N__", str(args.top))
    OUT.write_text(html, encoding="utf-8")
    print(f"Wrote {OUT} ({len(html) / 1024:.0f} KB)")
    print(f"Featured {len(data['nodes'])} entities, {len(data['links'])} connections")
    print("Open it by double-clicking the file, or File > Open in your browser.")


if __name__ == "__main__":
    main()