# AI_USAGE.md

AI assistance was used heavily in this exercise. This file records what was done by AI, what I directed, and what has and has not been checked. At my instruction the AI coding assistant wrote the final wording of this file, limited to what my design notes (`prompt.md`) and the build session record.

## AI Tools Used

- **An AI chat assistant, for the design discussion before the build.** I gave it my ideas and objections, and it turned them into the build specification. My side of that conversation is in `prompt.md`.
- **Claude Code (Anthropic), model Claude Fable 5.2, in VS Code.** Used for the build session that produced this repository: code, tests, evaluation, documents, and the Git commit and push.
- **OpenAI API** (`gpt-6-luna` through the Decisions API; `gpt-6-luna`, `gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6.2-astra` through the Responses API). These are part of the product, not development aids.

## Where AI Helped

Claude Code did the following from the build specification and my follow-up instructions:

- **Implementation.** All of `aura/`: the BM25 index, CSV loading and cleaning, the six operations, the prompts, the OpenAI gateway, the LangGraph workflow, the FastAPI server and the page. Also the `Dockerfile` and `docker-compose.yml`.
- **API research.** It looked up OpenAI's Decisions API, model IDs, prices and strict-schema rules in the current documentation and the installed SDK's type definitions, because they post-date its training data.
- **Tests.** The 53-test pytest suite, the local OpenAI mock (`tests/fake_openai.py`) and the headless-Chrome check.
- **Evaluation material.** The ten additional test questions with their rationales, the independent derivation script, the expected-answer file and the evaluation runner.
- **Running the evaluation.** It ran the mocked tests and the browser check, then the live 20-case evaluation with the API key I supplied, and read the live answers.
- **Diagnosing and fixing what the live run showed.** The invented region filter, the misleading "rate limit" message for an account without credit, and the runner's handling of rate limits.
- **Documentation.** `README.md`, `EVALUATION.md`, `WALKTHROUGH.md` and this file.

## Where You Disagreed With Or Overrode AI

**In the design conversation** (my words are in `prompt.md`):

- **I pushed back on a deterministic answer path.** My reply to the assistant's proposal: "It is too complicated to deterministically generate a query, hence why I suggested that every question requires a model call." The built system sends every question through a model.
- **I asked for a simpler workflow.** "I do not understand your proposed workflow. Explain it in simple terms." The flow that came out of that is one sequence: search, route, answer, with at most one round of tools.
- **I kept the API key on the main search screen**, read from the page for each call, on the reasoning that an evaluator must supply their own key: "It's like a key to a vehicle."
- **I added model routing.** Using the Decisions API to pick a model by question complexity, and running BM25 first so the router sees the excerpts and table metadata, were my proposals. I also raised widening the choice of models.

**In the build session:**

- **I rejected the first page design.** The assistant produced its own look: a serif wordmark with a colour gradient and a ring, and a purple accent. I had it redone to follow a search-engine home page in colours, font, dimensions and spacing, with the wordmark in the green of the Powerfleet logo and no ring.
- **I reported that I could not paste into the API key field.** The assistant could not reproduce this in Chrome, where paste worked. It added explicit paste handling, a Paste button, a Show button, clean-up of pasted text, and made the launcher open the system browser. Pasting was then verified in headless Chrome, including with my real key.
- **I required `python -m aura` to open the browser by itself**, and a Docker option so the solution runs on any computer. Neither was in the assistant's first version.
- **I declined to hand-confirm a list of items the assistant had left in this file** and told it to finalise the documents. The statements here are therefore limited to what the record shows.

**Corrections the assistant made to its own work**, listed for transparency:

- Its first retrieval used the `rank_bm25` library. Scores were poor on a 22-section corpus, so it replaced it with a small BM25 using the Lucene IDF form and title weighting.
- Its first seed-question loader used a CSV parser and silently truncated Q8 at an unquoted comma. It switched to a three-field split and added a test.
- Its first tool schema put `null` inside the region enum. It changed this to OpenAI's documented nullable-enum form.
- Its first design trusted the model's optional arguments. The live run showed `gpt-6-luna` adding `region: "North"` to questions that named no region, which produced a wrong ranking for seed question Q4. It added a rule in code that a region filter applies only if the user named the region.
- Its first error handling reported an account without credit as a rate limit. It now reports a billing problem.

## Independent Design Decisions

**Mine, from my notes in `prompt.md`:**

- **Interface.** A search-engine style page with an "Aura" wordmark, a Sample Questions button that lists every question, a click that fills the box and starts the search, a result block under the search controls with the controls moving up, "Thinking..." with colours travelling round the border while loading, and the API key field above the wordmark.
- **Orchestration.** LangGraph.
- **Flow.** BM25 retrieval first; the retrieved text and the table metadata go to a model; the model never touches the databases, which are reached only through BM25 and a local query tool; every question gets a model call.
- **Cost control.** A Decisions API call that chooses the model by question complexity, given the BM25 results and the table metadata.
- **Delivery.** The repository on GitHub, and an assistant that tells me what it needs from me (the key, the repository).

**Proposed by the AI and accepted by me when I used the specification:**

- The six named operations with typed arguments and application-owned, read-only SQL.
- The budgets: one Decisions call and at most two Responses calls per turn, and at most five clarifying questions.
- The answer rules: citations, current over legacy sources, observation kept apart from cause, and the three "no data" cases.
- The evaluation requirements: expected answers derived before running, correctness judged separately from model selection, cost claims only from a measured comparison.

**Decided by the AI during implementation:**

- BM25 details: tokenisation, light stemming, title counted twice, the 25% relevance cut-off.
- Only `top_idle_assets` and `zero_trip_assets` results are rendered without a second model call.
- Citations are verified in code, and ones the model was never given are dropped.
- A router refusal or invalid choice is an error, with no fallback model.
- 2026-03-12 is the fixed reference date for evaluation.
- The wording of the ten additional questions, the expected-answer patterns, and the model anticipated for each case.
- "Recurring" means two or more distinct events.
- The region rule described above.

## Confidence And Limitations

**Confident:**

- Data loading, cleaning and the six operations. They are tested against values derived independently from the CSVs.
- The workflow wiring: routing request, call budget, clarification state, citation checking and key handling. All are covered by mocked tests and a browser check, and the live run confirmed that OpenAI accepts the Decisions and Responses requests for `gpt-6-luna`.
- The eleven live answers that completed: five pass the automatic checks, three more are correct on reading, and the three failures have a known cause with a tested fix.

**Weak or unverified:**

- **The live evaluation is incomplete.** Nine of twenty cases, including five seed questions, have no live answer. The OpenAI account behind my key had no paid credit, so the three larger models refused every call and `gpt-6-luna` stopped at 50 requests a day.
- **The fixes made after the live run have not been re-run live.** The region rule is code and is tested. The tightened clarification instruction is wording, and its effect is unknown.
- **The three larger models have never answered a question in this system.**
- **The Docker image has not been built.** Docker was not installed on the development machine.
- **Who checked what.** The verification recorded in the build session (tests, browser check, live run, reading of live answers) was run by the AI assistant. My own checking in that session was hands-on use of the running page, which is how the paste and browser-opening problems were found.
- The automatic verdicts are pattern checks and can pass an answer that overclaims.
- Retrieval is lexical and misses the key section for Q3 on the first search.
- Data coverage is limited to six query shapes.
