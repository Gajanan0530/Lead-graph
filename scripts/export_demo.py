"""Export a static, self-contained HTML demo from the Relate graph. No server, no Relate
install needed to view it: open the file in any browser.

v3: dashboard-style layout (KPI cards, toolbar, carded panels), color-codes entities by type,
color-codes connections by source document, dims unrelated edges on selection, search box,
and outlined node labels that stay legible over any background.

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
TOP_N = 25

DOC_PALETTE = ["#e8a33d", "#4fb0d8", "#c77dff", "#6fcf97", "#f28b82", "#9fa8da", "#ffb86c"]
TYPE_COLOR = {"person": "#6ea8fe", "organization": "#f2994a", "location": "#6fcf97"}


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
                     "c.stance AS stance, c.status AS status, d.id AS docid, d.title AS doc, "
                     "d.url AS url, k.id AS chunk "
                     "LIMIT 6", {"a": r["id"]})
        for f in found:
            entities.setdefault(f["xid"], {"name": f["xname"], "type": f["xtype"]})
            links.append({
                "a": r["id"], "b": f["xid"],
                "claim": f"{f['s']} | {f['p']} | {f['o']}",
                "quote": f["quote"], "stance": f["stance"], "status": f["status"],
                "docid": f["docid"], "doc": f["doc"], "url": f["url"], "chunk": f["chunk"],
            })
    counts = {r["id"]: r["n"] for r in top}
    nodes = [{"id": eid, "name": e["name"], "type": e["type"], "count": counts.get(eid, 1)}
            for eid, e in entities.items()]

    doc_ids = sorted({l["docid"] for l in links})
    doc_titles = {l["docid"]: l["doc"] for l in links}
    doc_colors = {d: DOC_PALETTE[i % len(DOC_PALETTE)] for i, d in enumerate(doc_ids)}

    totals = rows(conn, "MATCH (n:Document) RETURN count(n) AS d UNION ALL "
                        "MATCH (n:Chunk) RETURN count(n) AS d UNION ALL "
                        "MATCH (n:Entity) RETURN count(n) AS d UNION ALL "
                        "MATCH (n:Claim) RETURN count(n) AS d")
    doc_n, chunk_n, ent_n, claim_n = (r["d"] for r in totals)
    return {
        "nodes": nodes, "links": links,
        "docs": [{"id": d, "title": doc_titles[d], "color": doc_colors[d]} for d in doc_ids],
        "stats": {"documents": doc_n, "chunks": chunk_n, "entities": ent_n, "claims": claim_n},
    }


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lead Graph - demo</title>
<style>
  :root {
    color-scheme: light dark;
    --bg:#f7f8fa; --surface:#ffffff; --fg:#14181f; --muted:#6b7280; --line:#e3e6ea;
    --card-shadow: 0 1px 2px rgba(16,24,40,0.06), 0 1px 3px rgba(16,24,40,0.08);
    --accent:#1a5fb4; --radius:12px;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg:#0f1115; --surface:#171a21; --fg:#eef0f3; --muted:#9aa3af; --line:#2a2f3a;
      --card-shadow: 0 1px 2px rgba(0,0,0,0.4), 0 2px 8px rgba(0,0,0,0.35);
      --accent:#6ea8fe;
    }
  }
  * { box-sizing: border-box; }
  body { margin:0; font-family: -apple-system, "Segoe UI", system-ui, sans-serif; background:var(--bg); color:var(--fg); }

  .topbar { background:var(--surface); border-bottom:1px solid var(--line); padding:18px 24px 16px; position:relative; }
  .topbar::after { content:""; position:absolute; left:0; bottom:-1px; width:100%; height:3px;
    background:linear-gradient(90deg, var(--accent), #8f5bdc); }
  .topbar h1 { margin:0 0 4px; font-size:1.3rem; font-weight:700; letter-spacing:-0.01em; }
  .topbar p { margin:0; color:var(--muted); font-size:0.86rem; max-width:860px; line-height:1.45; }

  .kpis { display:flex; gap:12px; padding:14px 24px; flex-wrap:wrap; }
  .kpi { background:var(--surface); border:1px solid var(--line); border-radius:var(--radius);
    box-shadow:var(--card-shadow); padding:10px 18px; min-width:110px; }
  .kpi .n { font-size:1.4rem; font-weight:700; line-height:1.1; }
  .kpi .label { font-size:0.74rem; color:var(--muted); text-transform:uppercase; letter-spacing:0.04em; margin-top:2px; }

  .toolbar { display:flex; gap:22px; align-items:center; flex-wrap:wrap; padding:0 24px 14px; }
  .toolbar .group { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .toolbar .group-label { font-size:0.72rem; color:var(--muted); text-transform:uppercase; letter-spacing:0.05em; margin-right:2px; }
  #search { padding:8px 12px; border-radius:8px; border:1px solid var(--line); background:var(--bg);
    color:var(--fg); font-size:0.86rem; min-width:230px; }
  #search:focus { outline:2px solid var(--accent); outline-offset:1px; }
  .chip { display:inline-flex; align-items:center; gap:6px; font-size:0.78rem; color:var(--muted);
    background:var(--surface); border:1px solid var(--line); border-radius:999px; padding:3px 10px 3px 6px; }
  .chip .swatch { width:9px; height:9px; border-radius:50%; display:inline-block; }

  .layout { display:grid; grid-template-columns: 1fr 380px; gap:16px; padding:0 24px 24px; height:calc(100vh - 190px); }
  .card { background:var(--surface); border:1px solid var(--line); border-radius:var(--radius);
    box-shadow:var(--card-shadow); overflow:hidden; display:flex; flex-direction:column; }
  #graph { flex:1; min-height:0; }
  svg { width:100%; height:100%; display:block; }
  #panel { padding:16px; overflow:auto; }
  #panel h2 { margin:0 0 12px; font-size:1.05rem; }

  .node circle { stroke:var(--surface); stroke-width:2px; cursor:pointer; transition:opacity 0.15s; }
  .node text { font-size:10.5px; fill:var(--fg); pointer-events:none; transition:opacity 0.15s;
    paint-order:stroke; stroke:var(--surface); stroke-width:3px; stroke-linejoin:round; }
  .link { stroke-opacity:0.6; transition:opacity 0.15s; }
  .dim { opacity:0.1; }

  .claim { border:1px solid var(--line); border-radius:10px; padding:12px; margin-bottom:12px;
    background:var(--bg); animation:fadein 0.18s ease-out; }
  @keyframes fadein { from{opacity:0; transform:translateY(2px);} to{opacity:1; transform:translateY(0);} }
  .claim strong { font-size:0.95rem; }
  .claim .tags { margin:6px 0; display:flex; flex-wrap:wrap; gap:5px; }
  .claim .tags span { font-size:0.68rem; padding:2px 8px; border-radius:999px; border:1px solid var(--line);
    color:var(--muted); text-transform:uppercase; letter-spacing:0.03em; }
  .claim .doctag { color:#fff; border:none; }
  .claim .line { font-size:0.88rem; margin:4px 0; color:var(--fg); }
  .claim blockquote { margin:8px 0; font-style:italic; font-size:0.88rem; color:var(--fg);
    padding-left:10px; border-left:3px solid var(--line); }
  .claim .src { font-size:0.78rem; color:var(--muted); }
  .claim a { color:var(--accent); text-decoration:none; font-weight:600; }
  .claim a:hover { text-decoration:underline; }
  .hint { color:var(--muted); font-size:0.88rem; text-align:center; margin-top:40px; line-height:1.5; }
</style>
</head>
<body>
<div class="topbar">
  <h1>Lead Graph &mdash; evidence-backed investigative research</h1>
  <p>Click or search for any entity to see its connections. Every link traces back to one exact
     quoted passage from a named public document &mdash; this is a research lead finder, not a
     conclusion generator.</p>
</div>
<div class="kpis" id="stats"></div>
<div class="toolbar">
  <div class="group">
    <span class="group-label">Find</span>
    <input id="search" type="text" placeholder="Search an entity, e.g. Oswald&hellip;" autocomplete="off">
  </div>
  <div class="group" id="legend-types"><span class="group-label">Entity type</span></div>
  <div class="group" id="legend-docs"><span class="group-label">Source document</span></div>
</div>
<div class="layout">
  <div class="card"><div id="graph"></div></div>
  <div class="card"><div id="panel"><p class="hint">Click a node, or search above,<br>to see its connections and evidence here.</p></div></div>
</div>
<script>
const DATA = __DATA_JSON__;
const TYPE_COLOR = __TYPE_COLOR_JSON__;
</script>
<script>
(function () {
  const s = DATA.stats;
  document.getElementById("stats").innerHTML = [
    ["Documents", s.documents], ["Passages", s.chunks],
    ["Entities", `${s.entities} <span style="font-size:0.7rem;color:var(--muted);font-weight:400">(top ${DATA.nodes.length} shown)</span>`],
    ["Claims", s.claims],
  ].map(([label, n]) => `<div class="kpi"><div class="n">${n}</div><div class="label">${label}</div></div>`).join("");

  document.getElementById("legend-types").innerHTML += Object.entries(TYPE_COLOR).map(([t, c]) =>
    `<span class="chip"><span class="swatch" style="background:${c}"></span>${t}</span>`).join("");
  document.getElementById("legend-docs").innerHTML += DATA.docs.map(d =>
    `<span class="chip"><span class="swatch" style="background:${d.color}"></span>${d.title}</span>`).join("");

  const svgNS = "http://www.w3.org/2000/svg";
  const container = document.getElementById("graph");
  const svg = document.createElementNS(svgNS, "svg");
  container.appendChild(svg);

  const nodes = DATA.nodes.map(n => Object.assign({}, n));
  const idToNode = Object.fromEntries(nodes.map(n => [n.id, n]));
  const links = DATA.links.filter(l => idToNode[l.a] && idToNode[l.b]);
  links.forEach(l => { l.docColor = (DATA.docs.find(d => d.id === l.docid) || {}).color || "#999"; });

  function layout() {
    const w = container.clientWidth || 600, h = container.clientHeight || 600;
    const cx = w / 2, cy = h / 2, r = Math.min(w, h) / 2 - 64;
    nodes.forEach((n, i) => {
      const angle = (2 * Math.PI * i) / nodes.length;
      n.x = cx + r * Math.cos(angle);
      n.y = cy + r * Math.sin(angle);
    });
  }
  layout();
  window.addEventListener("resize", () => { layout(); draw(); });

  let nodeEls = {}, linkEls = [];

  function draw() {
    svg.innerHTML = "";
    const g = document.createElementNS(svgNS, "g");
    svg.appendChild(g);
    linkEls = [];
    links.forEach(l => {
      const a = idToNode[l.a], b = idToNode[l.b];
      const line = document.createElementNS(svgNS, "line");
      line.setAttribute("class", "link");
      line.setAttribute("stroke", l.docColor);
      line.setAttribute("stroke-width", "1.6");
      line.setAttribute("x1", a.x); line.setAttribute("y1", a.y);
      line.setAttribute("x2", b.x); line.setAttribute("y2", b.y);
      g.appendChild(line);
      linkEls.push({ el: line, a: l.a, b: l.b });
    });
    nodeEls = {};
    nodes.forEach(n => {
      const grp = document.createElementNS(svgNS, "g");
      grp.setAttribute("class", "node");
      grp.setAttribute("transform", `translate(${n.x},${n.y})`);
      const circle = document.createElementNS(svgNS, "circle");
      circle.setAttribute("r", Math.min(17, 6 + Math.sqrt(n.count)));
      circle.setAttribute("fill", TYPE_COLOR[n.type] || "#888");
      grp.appendChild(circle);
      const text = document.createElementNS(svgNS, "text");
      text.setAttribute("x", 11); text.setAttribute("y", 4);
      text.textContent = n.name;
      grp.appendChild(text);
      grp.addEventListener("click", () => selectEntity(n.id));
      g.appendChild(grp);
      nodeEls[n.id] = grp;
    });
  }
  draw();

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }

  function highlight(id) {
    const related = new Set();
    linkEls.forEach(({ el, a, b }) => {
      const touches = a === id || b === id;
      el.classList.toggle("dim", !touches);
      if (touches) { related.add(a); related.add(b); }
    });
    Object.entries(nodeEls).forEach(([nid, grp]) => {
      grp.style.opacity = (nid === id || related.has(nid)) ? "1" : "0.25";
    });
  }

  function selectEntity(id) {
    highlight(id);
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
      const tags = [`<span>${escapeHtml(l.stance)}</span>`, `<span>${escapeHtml(l.status)}</span>`,
        `<span class="doctag" style="background:${l.docColor}">${escapeHtml(l.doc)}</span>`];
      html += `<div class="claim">
        <strong>${escapeHtml(other ? other.name : "?")}</strong>
        <div class="tags">${tags.join("")}</div>
        <div class="line">${escapeHtml(l.claim)}</div>
        <blockquote>&ldquo;${escapeHtml(l.quote)}&rdquo;</blockquote>
        <div class="src">${escapeHtml(l.doc)} &middot; <a href="${escapeHtml(l.url)}" target="_blank" rel="noopener">view source</a></div>
      </div>`;
    });
    panel.innerHTML = html;
  }

  const search = document.getElementById("search");
  search.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    const q = search.value.trim().toLowerCase();
    if (!q) return;
    const match = nodes.find(n => n.name.toLowerCase().includes(q));
    if (match) selectEntity(match.id);
  });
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
    html = (TEMPLATE
            .replace("__DATA_JSON__", json.dumps(data))
            .replace("__TYPE_COLOR_JSON__", json.dumps(TYPE_COLOR)))
    OUT.write_text(html, encoding="utf-8")
    print(f"Wrote {OUT} ({len(html) / 1024:.0f} KB)")
    print(f"Featured {len(data['nodes'])} entities, {len(data['links'])} connections, "
         f"{len(data['docs'])} source documents")
    print("Open it by double-clicking the file, or File > Open in your browser.")


if __name__ == "__main__":
    main()