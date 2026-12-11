## Lead Graph



A provenance-first investigative research graph. It maps how official reports describe people,

places, and organizations connected to the JFK assassination investigation — and, just as

importantly, where those reports agree, disagree, or leave gaps.



\*\*This is a research tool, not a verdict.\*\* Every connection you see traces back to an exact

quoted passage from a named, public document. The graph never states or implies who was

responsible for anything; it only shows what the source documents say, and lets you follow

every claim back to its source.



\## Use case



Investigative and historical research usually means reading hundreds of pages across multiple

documents and manually tracking who said what, where sources agree, and where they contradict.

Lead Graph automates the first pass: it extracts verifiable claims from official reports, links

the people/places/organizations they mention, and lets a researcher ask "how are X and Y

connected?" and get back an evidence-backed path instead of a hunch.



A concrete example the graph surfaces automatically: the 1979 House Select Committee on

Assassinations (HSCA) report states that "the Warren Commission conducted a thorough and

professional investigation into the responsibility of Lee Harvey Oswald for the assassination"

— and separately, that "the responsibility of the Secret Service to investigate the assassination

was terminated when the Federal Bureau of Investigation assumed primary investigative

responsibility." Both are findable by asking the graph how the Warren Commission, the FBI, and

the Secret Service are connected — with the exact quote and source link attached to each.



\## How it uses Relate



\- \*\*Mode: single file.\*\* The graph lives in `store/lead\_graph.rl`, one portable file committed

&#x20; to this repo.

\- \*\*Why this mode:\*\* the dataset is modest (a few hundred documents' worth of passages) and the

&#x20; project needs to be inspectable and clonable by judges with zero setup — a single file is the

&#x20; simplest thing that satisfies that.

\- \*\*What the graph models:\*\* `Document` → `Chunk` (a passage) → `Claim` (a subject/predicate/object

&#x20; extracted from that passage, carrying its exact quote, a stance label, and a status) →

&#x20; `Entity` (a person, place, or organization). Claims link to entities via `SUBJECT` and

&#x20; `MENTIONS`; entities link to the chunks they appear in via `MENTIONED\_IN`.

\- \*\*Relate features used:\*\* persistent single-file storage, Cypher pattern matching, shortest-path

&#x20; queries (`ANY SHORTEST`, `SHORTEST k`) for multi-hop lead-finding, full-text indexes on claim

&#x20; and chunk text, and uniqueness constraints on every node type.



\## Data sources



\- Warren Commission Report (1964): Chapter 1 (Summary and Conclusions), Chapter 6

&#x20; (Investigation of Possible Conspiracy), Appendix 5 (List of Witnesses), from the U.S.

&#x20; National Archives' web edition.

\- House Select Committee on Assassinations Report (1979): Summary of Findings, Introduction,

&#x20; Part I.D (agency and department performance), Part III (Recommendations), also from the

&#x20; National Archives.



Both are U.S. government publications in the public domain. We use text only, never the scanned

images, and we deliberately excluded ballistic, forensic, and medical sections to keep the

corpus institutional rather than graphic.



\## Pipeline



1\. `scripts/fetch\_sources.py` / `scripts/fetch\_hsca.py` — download report pages as clean text,

&#x20;  recording a SHA-256 fingerprint of each for provenance (`data/sources.json`).

2\. `scripts/e2\_ner.py` / `scripts/extract\_entities.py` — GLiNER (Apache-2.0) finds people,

&#x20;  organizations, and locations in each passage.

3\. `scripts/e3\_claims.py` / `scripts/scale\_claims.py` — Qwen2.5-7B-Instruct (Apache-2.0), run

&#x20;  locally via Ollama, extracts subject/predicate/object claims with an exact supporting quote.

4\. `scripts/e3\_v2.py` — every claim is checked in code, not trusted blindly: its quote must

&#x20;  really appear in the source passage, its subject and object must appear in the text, numbers

&#x20;  in the quote must appear in the passage, and the claim's own words must be substantially

&#x20;  supported by its own quote. Claims that fail any check are discarded before they ever reach

&#x20;  the graph.

5\. `scripts/build\_graph.py` — resolves name variants (e.g., "Oswald" vs. "Lee Harvey Oswald" vs.

&#x20;  "Lee H. Oswald"), flags genuinely ambiguous names (e.g., several different people named

&#x20;  "Johnson" or "Tippit") instead of guessing, excludes claims that state something did \*not\*

&#x20;  happen from default lead-finding, and writes everything into `store/lead\_graph.rl`.

6\. `scripts/leads.py` — command-line tool: ask how two entities are connected, or explore

&#x20;  everyone connected to one entity, and see the full evidence trail for each hop.

7\. `scripts/export\_demo.py` — exports a static, self-contained `demo/index.html`: no server, no

&#x20;  Relate install needed, just open it in a browser.



\## Setup and run



```powershell

python -m venv .venv

.venv\\Scripts\\Activate.ps1   # or source .venv/bin/activate on macOS/Linux

pip install -r requirements.txt

```



Rebuild the graph from the tracked data (no re-scraping or re-extraction needed):



```powershell

python scripts\\build\_graph.py --source all

```



Try a lead:



```powershell

python scripts\\leads.py "Warren Commission"

python scripts\\leads.py "Marina Oswald" "Ruth Paine"

```



Open the no-install visual demo:



```powershell

python scripts\\export\_demo.py --top 25

\# then open demo/index.html in any browser

```



Query the graph as an agent, read-only:



```powershell

relate serve --mcp stdio --database store\\lead\_graph.rl --read-only

```



\## Honest evaluation



\- \*\*Entity extraction (GLiNER):\*\* hand-marked against 10 sampled passages (98 entity instances):

&#x20; precision 0.89, recall 0.93, F1 0.91.

\- \*\*Claim extraction (Qwen2.5-7B + automatic grounding checks):\*\* of 1,671 extracted claims,

&#x20; 1,179 (71%) pass the automatic grounding checks. A random sample of 40 of those claims was

&#x20; reviewed by hand: 39/40 (98%) were faithful to their quote, with a 95% confidence range of

&#x20; 87%–100% given the small sample size. This sample was drawn across the full dataset rather

&#x20; than stratified by document, so it is not a separate, independent measurement of the

&#x20; HSCA-specific claims alone.

\- \*\*Reviewing was done by one person\*\* (the project author, with guidance), not an independent

&#x20; panel. This is a real limitation, stated plainly rather than hidden.

\- \*\*Final graph size:\*\* 7 documents, 556 passages, 700 entities, 1,671 claims (1,179 passing

&#x20; automatic grounding checks).



\## Limitations



\- This is a provenance and contradiction-mapping tool, not a conclusion-generating one. It does

&#x20; not and cannot determine what actually happened in 1963; it only shows what official documents

&#x20; state, and where they differ.

\- Claim extraction is probabilistic. Every claim's "machine\_extracted" status and its exact

&#x20; quote are shown precisely so a reader can verify it themselves rather than take it on faith.

\- Name resolution is rule-based and was checked by hand against the real output; a short list of

&#x20; genuinely ambiguous names (several different people sharing one surname, such as Johnson,

&#x20; Tippit, or Paine) is flagged in the graph rather than silently guessed.

\- The corpus is a curated subset of two reports, not their entirety, chosen to stay within the

&#x20; hackathon's time constraints and to avoid graphic/forensic content.



\## AI tool use



See `AI\_USAGE.md` for the full disclosure. In summary: Claude (Anthropic) was used for

architecture and planning; GLiNER and Qwen2.5-7B-Instruct (both Apache-2.0, run locally)

are used in the extraction pipeline itself.



\## License



MIT License. See \[LICENSE.txt](LICENSE.txt) for the full text.

