# The Threshing Floor Scribe's Desk

A multi-agent system with one shared memory, built for **ContextCon:
Remember Everything** (Yugabyte / HackerEarth, deadline Jan 17, 2027).

## What it is

Modeled on a real ministry workflow — 944+ scripture-based doctrine
assessments forged under locked rules — rebuilt as three agents that
share a single memory layer:

- **Forger** — drafts a real assessment of the specific post with an
  LLM (Gemini, free tier; `forger_llm.py`), fed the locked template,
  the office appointment, and the author's history recalled from shared
  memory before writing a word. Checker failures go back to the model
  with the findings for one revision pass. Set `GEMINI_API_KEY` to run
  it; without a key it falls back to a template sample.
- **Scripture Checker** — verifies the draft against locked rules
  (zero standalone "if", exactly four KJV Pillars, Exodus 20:16 cited,
  bare naming line, no "brother" address, distinct persons) and returns
  structured findings.
- **Memory Keeper** — stores rules, author history, verdicts, and a
  decision trace explaining *why* each agent acted.

The demo moment: submit the same author twice. The second run recalls
the first — prior verdict, prior topic — unprompted, and the trace view
shows the reasoning. One agent's learning becomes every agent's advantage.

## Architecture

```
post ──> Forger ──> draft ──> Scripture Checker ──> findings
           │                        │                     │
           └──────── shared MemoryStore ──────────────────┘
                     (Meko datapack / local JSON)
                              │
                        Memory Keeper ──> decision traces
```

`memory.py` defines one `MemoryStore` interface
(`add_memory`, `search`, `add_trace`, `traces`) with two backends:

- **MekoMemory** — client for the Meko MCP endpoint
  (`https://mcp.mekodata.ai/mcp`): JSON-RPC 2.0 over HTTP, SSE
  (`data: ` line) responses, `Authorization: Bearer $MEKO_API_KEY`.
  This is the ContextCon context layer: one conversation holds the
  shared memory and decision traces across agents and sessions.
  Tools used: `conversation_create` (lazily, once), `memory_add`,
  `memory_search`, `memory_get_all`. Records are stored as text
  prefixed `[kind] ` with metadata JSON appended, and parsed back
  into the same record shape `LocalMemory` returns, so agents cannot
  tell which backend is underneath.
  *Status: endpoint, `initialize`, `tools/list`, and tool names
  verified live; client parsing unit-tested against a mocked
  transport. Set `MEKO_API_KEY` (never commit it) to switch backends;
  `MEKO_MCP_URL` overrides the endpoint.*
- **LocalMemory** — JSON file store implementing the same interface, so
  the demo runs anywhere with no key and no installs (Python stdlib only).

`open_memory()` picks Meko when a key is present, local otherwise.
Swapping the backend swaps the memory for all three agents at once.

## How Meko is used

Every agent reads and writes the same Meko conversation: the Forger searches
author history before drafting, the Checker writes a trace per rule
verdict, the Memory Keeper promotes assessments and rules into shared
memory. Auditability theme: "why did the agent do that?" is answered
from the trace panel in seconds.

## Run it

```bash
python3 main.py --author "Sample Author A"   # CLI demo, run twice to see recall
python3 app.py                               # web UI at http://localhost:8765
python3 seed.py                              # seed sample rules/assessments
```

No dependencies beyond Python 3.10+ stdlib.

## Demo script outline (<5 min)

1. The problem: agents forget; every session re-teaches the rules.
2. Paste a post → Forger drafts, Checker verifies, trace explains.
3. Same author again → desk recalls prior assessment unprompted.
4. Break a rule live (add an "if") → Checker flags it, trace shows why.
5. The true story: this workflow ran 900+ real assessments; Meko makes
   the memory shared, governed, and portable across agents.

## Data note

Sample data uses generic invented authors. No real people, no private
information.
