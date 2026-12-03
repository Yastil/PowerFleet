# Aura

Aura is a localhost assistant for a fleet and asset management team. It answers two kinds of question from the supplied input pack:

- **Technical support**: grounded in the Markdown documents in `input/docs/`, with the filename and heading cited.
- **Data questions**: answered by fixed, read-only SQL queries over the CSV files in `input/data/`, with the rows shown.

It asks a clarifying question when a request is too vague, says so when the evidence does not support an answer, and declines requests that are not about the documents or the data.

![Aura home page with the sample questions open](docs/screenshots/home.png)

## Run it

You need an OpenAI API key on an account with paid credit, and Python 3.11 or newer (or Docker).

```bash
git clone https://github.com/Yastil/PowerFleet.git
cd PowerFleet
python3 -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m aura                      # serves http://127.0.0.1:8000 and opens it in your browser
```

With Docker instead: `docker compose up --build`, then open http://127.0.0.1:8000. The Docker files are untested, because Docker was not installed on the development machine.

Paste the key into the **API Key** field at the bottom of the page. Then type a question and press Enter, or pick one from **Sample Questions**.

- **Getting a key:** create one at https://platform.openai.com/api-keys. The account needs paid credit, because the router may choose any of four models.
- **Where the key goes:** it stays in the tab's memory and is sent to the local server with each question. It is never written to browser storage, URLs, logs, saved results or Git.

### Tests and evaluation

```bash
pip install -r requirements-dev.txt
python -m pytest                    # 56 tests, mocked OpenAI, no key needed
python -m eval.run_eval --ui        # live: 20 cases through the real page (needs playwright and Chrome)
python -m eval.run_eval             # live: the same cases without the browser
```

The live commands ask for the key with hidden input. **Latest live result (2026-12-03): 20 of 20 cases pass, at an estimated $0.06 for the set.** Details are in `EVALUATION.md`, and every answer is in `eval/results/live.md`.

![A live answer with its sources and evidence](docs/screenshots/answer.png)

## How it works

Every question, typed or picked from the sample list, takes the same path.

```mermaid
flowchart TD
    Q[User question or clarification reply] --> B[BM25 search over doc sections<br/>local, up to 4 excerpts]
    B --> D[Decisions API, gpt-6-luna<br/>question + excerpts + table metadata<br/>one fixed-choice question: selected_model]
    D --> M[Responses call 1 with the selected model<br/>evidence + six strict tool schemas]
    D -->|router declines the request| F[Check citations, show result]
    M -->|answer, clarification or limitation| F
    M -->|tool calls| T[Local handlers validate arguments<br/>and run read-only SQL or BM25]
    T -->|a plain ranking or list| R[Render rows directly]
    T -->|needs explanation| E[Responses call 2, same model<br/>tool results plus documentation for the<br/>codes and alert types found in them<br/>no further tools]
    R --> F
    E --> F
```

1. **Prepare.** At startup the documents are split by heading into 22 sections and indexed with BM25. The CSVs are loaded into in-memory SQLite, with duplicate alert rows collapsed, legacy asset IDs normalised and blank numbers stored as missing.
2. **Retrieve.** BM25 returns up to four sections, each labelled current or superseded.
3. **Route.** One Decisions API call to `gpt-6-luna` picks the cheapest of four models likely to answer correctly. It sees the question, the excerpts and the table metadata.
4. **Answer.** The chosen model answers, asks one clarifying question, states a limitation, or requests an operation by name with typed arguments. It has no database connection.
5. **Run tools.** Local handlers validate the arguments and bind them to SQL that I wrote.
6. **Finish.** A plain ranking or list is rendered by code. Anything else goes back to the same model once. A citation is kept only if that source was really given to the model.

**Budget per turn:** one Decisions call and at most two Responses calls. At most five clarifying questions per request.

| Operation | Returns |
|---|---|
| `search_docs` | One more BM25 search, excluding sections already supplied |
| `top_idle_assets` | Idle-time ranking for one day |
| `zero_trip_assets` | Assets with a recorded trip count of 0 |
| `asset_battery_alerts` | Battery alerts and daily minimum voltage for one asset |
| `refrigerated_temperature` | Daily average temperature and distinct temperature alerts |
| `maintenance_follow_up` | Alerts that recur for an asset, with its daily metrics |

Every result carries the rows, units, filters, source files and a list of gaps. The gaps let an answer tell a recorded zero from an empty result and from a date outside the data.

## Why this design

- **Fixed operations, not model-written SQL.** The model supplies values, never SQL. Each query is tested, cannot be injected, and always applies the data fixes.
- **Retrieval before routing.** The router sees what was found and what the tables hold, so it judges the work that remains.
- **Code where code is enough.** Rankings and lists are rendered from the rows, so a model cannot misreport a number.
- **Evidence carries its authority.** Each excerpt is labelled current or superseded, and citations are checked in code.
- **The user's words decide the filters.** A region filter the user never named is dropped, and the answer says so.

## Assumptions

- "Today" is the current UTC date. The evaluation pins it to 2026-03-12 (`AURA_REFERENCE_DATE`), so "yesterday" is the last day with data.
- All dates are UTC.
- `A-108` is asset `A108`. Alert rows identical in every field are one event. Blank numbers are missing, not zero.
- "Recurring" means two or more distinct events for one asset.
- Thresholds such as 11.8 V and 2 to 8 °C come from the documents, not from SQL.

## Trade-offs made on purpose

| Choice | What it buys | What it costs |
|---|---|---|
| Six fixed operations | Tested, safe, consistent data handling | A data question outside them gets a limitation |
| One tool round, two Responses calls | Bounded cost and latency | The model cannot ask for more after seeing a result |
| BM25 only | No embedding service; exact match on codes such as E104 | A differently worded section can be missed |
| No fallback model | The model used is always the one the router chose | A wrongly refused question must be rephrased |
| In-memory database and state | Nothing to install | Open clarifications are lost on restart |

## Limitations and known failure modes

- **Model variance.** The 20 of 20 is one run. Earlier runs of the same questions had up to five cases not passing.
- **Routing did not pay for itself.** The cheapest model alone passed the same 20 cases at about one eighth of the cost.
- **Docker is untested.**
- **Retrieval can miss.** For "How should I troubleshoot repeated ignition anomalies?" the first search misses the First Checks section. The model recovers with its one extra search.
- **Narrow data coverage.** Six operations, two days of metrics. Any "trend" is two points.
- **Checks are shallow.** Evaluation verdicts are pattern checks, and the citation check confirms a source was supplied, not that it supports the sentence.
- **No authentication.** The server binds to 127.0.0.1 and is meant for one evaluator on one machine.

## For a production version

- **Credentials:** server-side secret storage with per-tenant keys.
- **Observability:** a trace per turn (router choice, tool arguments, row counts, tokens) and dashboards for routing mix, clarification rate and cost.
- **Drift:** pin model versions and re-run the evaluation on every model, prompt or schema change.
- **Guards:** per-user rate limits and a daily spend cap, on top of the existing call budget and timeout.
- **Data:** query a warehouse through the same typed operations, with access control per customer.
- **State:** a persistent conversation store with a retention policy.

## With another one to two days

1. Repeat the evaluation several times per configuration on a larger, harder question set, then keep or remove the router on that evidence.
2. Score groundedness with a human rubric or a calibrated judge model.
3. Add one guarded aggregate operation (allow-listed metric, grouping, date range) to widen data coverage.
4. Add embeddings next to BM25 once the corpus outgrows a few dozen sections.
5. Persistent state, streaming answers, and CI that runs the mocked suite on every change.

## Repository layout

```
aura/     application: retrieval, database, tools, prompts, OpenAI gateway, workflow, server, page
eval/     additional questions, expected answers, runner, saved live results
tests/    mocked test suite, OpenAI mock, browser check
input/    the supplied input pack, unchanged
docs/     screenshots
```

Other documents: `EVALUATION.md`, `WALKTHROUGH.md`, `AI_USAGE.md`.
