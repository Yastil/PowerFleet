# Aura

Aura is a localhost assistant for a fleet and asset management team. It answers two kinds of question from the supplied input pack:

- **Technical support**: grounded in the Markdown documents in `input/docs/`, with the filename and heading cited.
- **Data questions**: answered by fixed, read-only SQL queries over the three CSV files in `input/data/`, with the rows shown.

It asks a clarifying question when a request is underspecified and says so when the evidence does not support an answer.

![Aura home page](docs/screenshots/home.png)

## Run it

You need an OpenAI API key (see below) and either Docker or Python 3.11 or newer.

**1. Get the code**

```bash
git clone https://github.com/Yastil/PowerFleet.git
cd PowerFleet
```

Or download the ZIP from GitHub and unpack it.

**2a. Start with Python** (the tested path)

```bash
python3 -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m aura                      # serves http://127.0.0.1:8000 and opens it in your browser
```

Add `--no-browser` to stop the page opening by itself, or `--port 8080` to use another port.

**2b. Or start with Docker**

```bash
docker compose up --build           # then open http://127.0.0.1:8000
```

Without Compose: `docker build -t aura .` then `docker run --rm -p 127.0.0.1:8000:8000 aura`. The port is published to this computer only. The Docker files have not been built on the development machine, which had no Docker; see Limitations.

**3. Use it**

Paste an OpenAI API key into the field at the top right, then type a question or pick one from **Sample Questions**. Press Ctrl+C in the terminal to stop.

Use a normal browser (Chrome, Edge, Safari, Firefox). An editor's built-in preview pane may not let you paste into the page.

### Getting an OpenAI API key

1. Sign in at https://platform.openai.com/api-keys.
2. Use the project selector at the top left to choose the project that should be billed (or create one).
3. Click **Create new secret key**, give it a name, keep the project you selected, and create it.
4. Copy the key once (it is shown only at creation) and paste it into the **OpenAI API key** field in Aura.

**The account needs paid credit** (Settings, then Billing). Every question makes one Decisions API call and one or two Responses API calls, and the router may choose any of `gpt-6-luna`, `gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6.2-astra`. On an account without credit only `gpt-6-luna` answers, capped at 50 requests a day, and Aura reports a billing error whenever the router picks a larger model. A question costs a fraction of a cent on `gpt-6-luna`.

The page keeps the key in the tab's memory and sends it to the local server in a request header with each question. The server passes it to the OpenAI client for that request only. It is not written to browser storage, URLs, logs, LangGraph checkpoints, evaluation results or Git. Reloading the page clears it. **Paste** reads the clipboard, **Show** reveals the field, and anything pasted around the key (a list marker, quotes, a line break) is removed.

### Tests and evaluation

```bash
pip install -r requirements-dev.txt
python -m pytest                    # 53 tests, MOCKED OpenAI, no key or network needed
python -m eval.run_eval             # LIVE: all 20 cases; prompts for the key with hidden input
python -m eval.run_eval --mock      # plumbing check against the local mock; not a quality result
```

`EVALUATION.md` explains the method and the results. `python -m tests.browser_check` drives the page in headless Chrome against the mock (needs `pip install playwright` and Google Chrome).

**Current status of the live evaluation:** run once on 2026-12-03. Eleven of twenty cases completed (five pass, three correct on reading, three fail from one cause that is now fixed in code). Nine were refused by OpenAI because the account had no credit. Details are in `EVALUATION.md`.

## How it works

Every submitted question, typed or picked from the sample list, takes the same path. The browser and the evaluation runner both call `Aura.ask()` in `aura/graph.py`.

```mermaid
flowchart TD
    Q[User question or clarification reply] --> B[BM25 search over doc sections<br/>local, up to 4 excerpts]
    B --> D[Decisions API, gpt-6-luna<br/>question + excerpts + table metadata<br/>one fixed-choice question: selected_model]
    D --> M[Responses call 1 with the selected model<br/>evidence + six strict tool schemas]
    M -->|answer, clarification or limitation| F[Check citations, show result]
    M -->|tool calls| T[Local handlers validate arguments<br/>and run read-only SQL or BM25]
    T -->|only rankings or lists| R[Render rows directly]
    T -->|needs explanation| E[Responses call 2, same model<br/>tool results, no further tools]
    R --> F
    E --> F
```

| Step | What happens | Where |
|---|---|---|
| Prepare evidence | At startup the Markdown files are split by heading into 22 sections and indexed with BM25. The three CSVs are loaded into in-memory SQLite, and a metadata summary (tables, joins, units, date coverage per table, caveats) is built from the loaded database. | `docs_index.py`, `database.py` |
| Retrieve | BM25 runs on the question plus any clarification replies. Up to four sections come back with filename, heading, and current or superseded status. Nothing comes back when nothing matches. | `docs_index.py` |
| Route | One `POST /v1/decisions` call with `gpt-6-luna`. The input is the question, the conversation, the excerpts and the metadata. The choice is read from the response, checked against the four model IDs, and used as the `model` argument of the Responses call. | `llm.py`, `config.py` |
| Answer | The selected model sees the same evidence plus six tool schemas. It either answers, asks one clarifying question, states a limitation, or requests tools. | `prompts.py`, `graph.py` |
| Tools | The model supplies typed arguments only, for example `top_idle_assets({"date":"2026-03-11","limit":5,"region":"North"})`. The handler validates them and binds them to an application-owned SQL statement. A region filter is applied only if the user named that region. The model has no database connection. | `tools.py` |
| Finish | Rankings and lists are rendered from the rows with no second model call. Anything that needs interpretation goes back to the same model once. Citations are checked against what the model was actually given. | `graph.py` |

**Budget per turn:** one Decisions call and at most two Responses calls. A clarification reply starts a new turn (new search, new routing) with the original question and the earlier replies preserved by a LangGraph checkpointer. At most five clarifying questions are allowed per original request; after that the reply schema no longer offers "clarification".

### The six operations

| Operation | Returns |
|---|---|
| `search_docs(query)` | One more BM25 search, excluding sections already supplied. |
| `top_idle_assets(date, limit, region)` | Idle-time ranking for one day. |
| `zero_trip_assets(region, date)` | Assets with a recorded trip count of 0, with engine hours, plus how many assets in scope have data. |
| `asset_battery_alerts(asset_id, start_date, end_date)` | Battery alert history and the daily minimum voltage on days that have metrics. |
| `refrigerated_temperature(region, date, asset_id)` | Daily average temperature and distinct temperature alerts for refrigerated assets. |
| `maintenance_follow_up(start_date, end_date, region)` | Alerts that recur for an asset, with that asset's daily metrics, plus alerts that occurred once. |

Every result carries the rows, units, applied filters, source files and a `gaps` list. The gaps are what let the answer distinguish a recorded zero, an empty result, and a date outside a table's coverage.

## Why this design

- **Fixed operations, not model-written SQL.** The questions in scope reduce to a handful of query shapes. Typed arguments bound to SQL I wrote are testable (each handler has exact-row tests), cannot be injected, and make the data-quality handling (deduplication, legacy IDs, missing values) impossible for a model to skip. The cost is coverage: see Limitations.
- **Retrieval before routing.** The router sees what retrieval already found and what the tables contain, so it judges the work that remains, not the length of the question.
- **Authority travels with the evidence.** Every excerpt carries `status: current` or `status: superseded` and the document's own authority note. Retrieval does not hide the legacy document, because a user may ask about it; the instructions tell the model when it may be used.
- **Deterministic where possible.** Rankings and lists are rendered by code from the returned rows. A model cannot misreport a number it never rewrites.
- **Citations are verified.** A cited section is kept only if it was in the excerpts or search results given to the model. A cited CSV is kept only if an operation over it ran. CSV sources of executed operations are added even if the model forgets them.
- **The user's words decide the filters.** In the live run the cheapest model added `region: "North"` to a question that named no region. A region the user never mentioned is now dropped in code and the result says so.
- **Structured replies.** The model returns `{kind, text, citations}` against a strict JSON schema, so the page can render an answer, a clarification with a reply field, or a limitation without parsing prose.

## Assumptions

- **Reference date.** "Today" is the current UTC date. Set `AURA_REFERENCE_DATE=YYYY-MM-DD` to pin it. The evaluation runner always injects 2026-03-12, the day after the last day of daily metrics, so "yesterday" means 2026-03-11 there. In the browser today, "yesterday" falls outside the data and Aura should say so. To get the evaluation's behaviour in the browser, start with `AURA_REFERENCE_DATE=2026-03-12 python -m aura`.
- **Region filters.** A region counts as named when its name appears in the question or a reply ("north", "Northern"). Any other way of referring to a region is treated as no filter, and the answer says it covers all regions.
- **Dates are UTC.** An alert belongs to the UTC date of its timestamp.
- **Legacy asset IDs.** An ID that is not in the registry is normalised by removing punctuation and upper-casing it, and accepted only if the result is in the registry (`A-108` becomes `A108`). The original form is kept in `source_asset_id`.
- **Duplicates.** Alert rows identical in every field after normalisation are one event. Rows that differ in any field stay separate, so the 10.2 C and 9.8 C readings for A108 are two events and the file's three rows count as two.
- **Blank numeric fields are missing**, not zero.
- **"Recurring"** means two or more distinct events of the same alert type or error code for one asset within the requested range.
- **Thresholds live in the documents**, not in SQL. The 11.8 V and 2 to 8 C limits come from the excerpts, and the model applies them to the returned rows.
- **Model IDs and prices** were read from OpenAI's model and pricing pages on 2026-12-03 and are fixed in `aura/config.py`.

## Trade-offs made on purpose

| Choice | What it buys | What it costs |
|---|---|---|
| Six fixed operations | Tested, injection-proof, consistent data handling | A data question outside those shapes (for example average engine hours by region) gets a limitation, not an answer |
| Every question goes through the router and a model | One path to explain, test and evaluate | A lookup that code could answer alone still pays two API calls |
| Direct rendering decided by operation type | Simple and predictable | A "why" question that only requests a list operation would get rows without explanation; the instructions tell the model to request another operation in that case |
| One tool round, two Responses calls | Bounded cost and latency | The model cannot react to a result by asking for more; it must state what is missing |
| BM25 only | No embedding service, exact matching of identifiers such as E104 and PX-200 | Vocabulary mismatch can miss a relevant section (see the failure case in `WALKTHROUGH.md`) |
| Router error surfaces as an error | The model used is always the one the Decisions API chose | No silent fallback when the router refuses or returns something invalid |
| In-memory database and checkpointer | Nothing to install or clean up | Open clarifications are lost on restart; one process only |

## Limitations and known failure modes

- **Live behaviour depends on the models, and the live evaluation is incomplete.** Eleven of twenty cases have live answers, all from `gpt-6-luna`. The three larger models have been selected by the router but never called, because the account had no credit. See `EVALUATION.md`.
- **The Docker image is untested.** The `Dockerfile` and `docker-compose.yml` are short and conventional, but Docker was not installed on the development machine, so they have not been built or run.
- **Clarifying questions are not reliable yet.** Live, the cheapest model answered "Show me the problem assets." with an assumption instead of asking. The instruction was tightened afterwards and has not been re-run.
- **Retrieval misses.** For "How should I troubleshoot repeated ignition anomalies?" the first search returns the Definition and Why It Matters sections of `ignition_anomalies.md` but not First Checks. The model has to notice (the `search_docs` description lists every document's headings) and spend its one extra search. Live, `gpt-6-luna` did.
- **The superseded document can outrank the current one.** For "What does error code E104 mean?" the legacy section scores highest. Correctness then rests on the status label and the model's instructions.
- **Narrow data coverage.** Only the six operations exist. `refrigerated_temperature` takes one date; a multi-day question needs several calls in the same round.
- **Two days of metrics.** Any "trend" is two points. The maintenance operation says so in its gaps, but a model may still overstate.
- **The citation check is structural.** It confirms a cited section was supplied, not that the sentence is supported by it.
- **Automatic verdicts are pattern checks.** They catch wrong numbers and missing citations; they cannot judge tone or subtle overclaiming. Each live answer still needs a human read.
- **Cost estimates** use published prices and reported token counts. They are not an invoice.
- **No authentication on the local server.** It binds to 127.0.0.1 only (in Docker, the port is published to 127.0.0.1 only) and is meant for one evaluator on one machine.

## Operational considerations for a production version

- **Credentials:** move the key server-side into a secret manager with per-tenant keys; the key-in-page model exists only because the evaluator supplies the key.
- **Observability:** each turn logs the conversation ID, outcome, selected model, operations, API-call count and latency. Production needs a trace per turn (router probabilities, tool arguments and row counts, token usage) and dashboards for routing mix, clarification rate, limitation rate and cost per question.
- **Model and price drift:** pin model snapshots, re-run the evaluation set on every model, prompt or schema change, and alert when the routing mix shifts.
- **Cost and latency guards:** the call budget, `max_output_tokens`, a 90 second timeout and one retry are in place. Add per-user rate limits and a daily spend cap.
- **Data freshness:** the CSVs load once at startup. A real deployment queries a warehouse through the same typed operations, with row-level access control per customer.
- **State:** replace the in-memory checkpointer with a persistent one, with a retention policy for conversations.
- **Safety:** tool arguments are validated and bound as parameters, the database is opened read-only after loading, and model text is rendered with DOM text nodes, never as HTML. Documents are trusted here; in production, retrieved text is untrusted input and needs the same care.

## With another one to two days

1. Complete the live evaluation on an account with credit, then run it against fixed-model baselines (`--force-model`, then `--compare`) and tune the routing descriptions from the measured results.
2. Add a human-scored groundedness rubric, or an LLM judge calibrated against human labels, to replace part of the pattern checks.
3. Add a guarded general aggregate operation (metric, grouping, date range from allow-lists) to widen data coverage without free-form SQL.
4. Give `refrigerated_temperature` a date range and add a per-asset "what happened on this day" operation for questions like Q7.
5. Hybrid retrieval (BM25 plus embeddings) once the corpus is larger than a few dozen sections, with a retrieval-only test set.
6. Persistent checkpointer, streaming answers, CI running the mocked suite on every change and the live set on a schedule.

## Repository layout

```
aura/            application: config, docs_index, database, tools, prompts, llm, graph, server, static/index.html
eval/            questions_additional.csv, expected.json, derive_expected.py, run_eval.py, results/ (live run output)
tests/           pytest suite (mocked), fake_openai.py (the mock), browser_check.py
input/           the supplied input pack, unchanged
docs/            screenshots
Dockerfile  docker-compose.yml  requirements.txt  requirements-dev.txt
README.md  EVALUATION.md  WALKTHROUGH.md  AI_USAGE.md
prompt.md        my design notes from before the build (see AI_USAGE.md)
```
