# AI_USAGE.md

AI assistance was used heavily in this exercise. This file records what was done by AI, what I directed, and what has and has not been checked. At my instruction the AI coding assistant wrote the final wording of this file, limited to what my design notes and the build sessions record. The design notes are my own working file and are not part of this repository.

## AI Tools Used

- **An AI chat assistant, for the design discussion before the build.** I gave it my ideas and objections, and it turned them into the build specification. The quotations below are my side of that conversation, from my design notes.
- **Claude Code (Anthropic), model Claude Fable 5.2, in VS Code.** Used for the build sessions that produced this repository: code, tests, evaluation, documents, and the Git commits and pushes.
- **OpenAI API** (`gpt-6-luna` through the Decisions API; `gpt-6-luna`, `gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6.2-astra` through the Responses API). These are part of the product, not development aids.

## Where AI Helped

Claude Code did the following from the build specification and my follow-up instructions:

- **Implementation.** All of `aura/`: the BM25 index, CSV loading and cleaning, the six operations, the prompts, the OpenAI gateway, the LangGraph workflow, the FastAPI server and the page. Also the `Dockerfile` and `docker-compose.yml`.
- **API research.** It looked up OpenAI's Decisions API, model IDs, prices and strict-schema rules in the current documentation and the installed SDK's type definitions, because they post-date its training data.
- **Tests.** The 56-test pytest suite, the local OpenAI mock (`tests/fake_openai.py`) and the headless-Chrome check.
- **Evaluation material.** The ten additional test questions with their rationales, the independent derivation script, the expected-answer file and the evaluation runner, including the option that drives the real page in a browser.
- **Running the evaluation.** It ran the mocked tests and the browser check. With the API keys I supplied it ran the live 20-case evaluation through the page five times, four fixed-model baselines, and 26 further questions of its own typed into the live page. It read the live answers and compared them with the expected behaviour.
- **Diagnosing and fixing what the live runs showed.** These are listed under "Corrections" below and in `EVALUATION.md`.
- **Documentation.** `README.md`, `EVALUATION.md`, `WALKTHROUGH.md` and this file.

## Where You Disagreed With Or Overrode AI

**In the design conversation:**

- **I pushed back on a deterministic answer path.** My reply to the assistant's proposal: "It is too complicated to deterministically generate a query, hence why I suggested that every question requires a model call." The built system sends every question through the router, and every question except a plain ranking or list through an answering model.
- **I asked for a simpler workflow.** "I do not understand your proposed workflow. Explain it in simple terms." The flow that came out of that is one sequence: search, route, answer, with at most one round of tools.
- **I kept the API key on the main search screen**, read from the page for each call, on the reasoning that an evaluator must supply their own key: "It's like a key to a vehicle."
- **I added model routing.** Using the Decisions API to pick a model by question complexity, and running BM25 first so the router sees the excerpts and table metadata, were my proposals. I also raised widening the choice of models.

**In the build sessions:**

- **I rejected the first page design.** The assistant produced its own look: a serif wordmark with a colour gradient and a ring, and a purple accent. I had it redone to follow a search-engine home page in colours, font, dimensions and spacing, with the wordmark in the green of the Powerfleet logo and no ring.
- **I reported that I could not paste into the API key field.** The assistant could not reproduce this in Chrome, where paste worked. It added explicit paste handling, clean-up of pasted text and a Show button, and made the launcher open the system browser.
- **I removed things the assistant had added to the page.** It had added a Paste button, a text label beside the key field, a help line under it, a footer bar, an "Aura Search" button and a shadow around the sample-question list. I had all of them taken out, moved the key field to the bottom of the page with only the words "API Key" under it, kept the Show button, gave the sample list a plain outline like the search box, and asked for more space between the sample questions.
- **I required `python -m aura` to open the browser by itself**, and a Docker option so the solution runs on any computer. Neither was in the assistant's first version.
- **I required live testing through the page**, with the key pasted in as an evaluator would, a spending cap of $5 on the key, and accuracy as the goal. The assistant's first live evaluation had called the workflow directly.
- **I kept my design notes and the assessment's own documents out of the repository**, so that it holds only the submission.
- **I declined to hand-confirm a list of items the assistant had left in this file** and told it to finalise the documents. The statements here are therefore limited to what the record shows.

**Corrections the assistant made to its own work**, listed for transparency:

- **The region schema.** Its first tool schema listed `null` among the allowed region values. It then removed `null` from that list, believing that declaring the type as nullable was enough. That change made it impossible for any model to leave the region empty, and it produced a wrong ranking for seed question Q4 in the first live run. The assistant first blamed the model and added a rule in code that a region applies only if the user named it. In the second round of live testing it found the real cause and put `null` back. The code rule remains as a second defence. `WALKTHROUGH.md` tells this as the failure case.
- **A refused request was reported as an error.** When the router refused the prompt-injection test, the page showed a failure. A refusal is now a "Request declined" outcome.
- **A count without its evidence.** An answer gave "2 alerts" with no times or readings. The instructions now require each counted record to be listed.
- **Two tables instead of an answer.** A question about one asset on two dates was answered with two full rankings. Direct rendering is now limited to a single plain ranking or list.
- **An unexplained error code.** An answer reported recurring E104 events without saying what E104 means. Aura now supplies the documentation for codes and alert types found in the data.
- **A misleading error message.** An account without credit was reported as a rate limit. It is now reported as a billing problem.
- **Retrieval.** Its first retrieval used the `rank_bm25` library. Scores were poor on a 22-section corpus, so it replaced it with a small BM25 using the Lucene IDF form and title weighting.
- **The seed-question loader.** Its first version used a CSV parser and silently truncated Q8 at an unquoted comma. It switched to a three-field split and added a test.
- **Evaluation checks.** Ten automatic verdicts rejected or flagged answers that were correct when read. The assistant widened those patterns and listed every change in `EVALUATION.md`.

## Independent Design Decisions

**Mine, from my design notes and my instructions during the build:**

- **Interface.** A search-engine style page with an "Aura" wordmark, a Sample Questions button that lists every question, a click that fills the box and starts the search, a result block under the search controls with the controls moving up, and "Thinking..." with colours travelling round the border while loading. The API key field at the bottom of the page with a Show button, and no separate search button.
- **Orchestration.** LangGraph.
- **Flow.** BM25 retrieval first; the retrieved text and the table metadata go to a model; the model never touches the databases, which are reached only through BM25 and a local query tool; every question gets a model call.
- **Cost control.** A Decisions API call that chooses the model by question complexity, given the BM25 results and the table metadata.
- **Delivery.** The repository on GitHub, a Docker option, and an assistant that tells me what it needs from me (the key, the repository).

**Proposed by the AI and accepted by me when I used the specification:**

- The six named operations with typed arguments and application-owned, read-only SQL.
- The budgets: one Decisions call and at most two Responses calls per turn, and at most five clarifying questions.
- The answer rules: citations, current over legacy sources, observation kept apart from cause, and the three "no data" cases.
- The evaluation requirements: expected answers derived before running, correctness judged separately from model selection, cost claims only from a measured comparison.

**Decided by the AI during implementation:**

- BM25 details: tokenisation, light stemming, title counted twice, the 25% relevance cut-off.
- Which results are rendered without a second model call: a single `top_idle_assets` or `zero_trip_assets` call, for a question that names no asset and does not ask why, how or to compare.
- Citations are verified in code, and ones the model was never given are dropped.
- A router refusal ends the turn as "declined". An invalid choice is an error. There is no fallback model.
- The region rule, and the automatic documentation lookup for codes found in results.
- 2026-03-12 is the fixed reference date for evaluation.
- The wording of the ten additional questions, the expected-answer patterns, and the model anticipated for each case.
- "Recurring" means two or more distinct events.

## Confidence And Limitations

**Confident:**

- Data loading, cleaning and the six operations. They are tested against values derived independently from the CSVs.
- The workflow wiring: routing request, call budget, clarification state, citation checking and key handling. All are covered by mocked tests and a browser check, and confirmed by the live runs through the page.
- The final live run: 20 of 20 cases pass through the page with all four models available, and every one of those answers was read. Four fixed-model baselines also pass 20 of 20.

**Weak or unverified:**

- **Who checked what.** The tests, the browser check, the live runs and the reading of the live answers were all done by the AI assistant. My own checking was hands-on use of the running page, which is how the paste, browser-opening and layout problems were found.
- **The 20 of 20 is a development-set result.** The fixes were developed against the same 20 questions, the assistant wrote ten of them and all of the checks, and each configuration was run once at its final state. In earlier runs of the same questions up to five cases did not pass, two of them because of real defects.
- **The automatic verdicts are pattern checks.** They were widened ten times after rejecting correct answers, and they can pass an answer that overclaims.
- **Routing, which was my idea, did not pay for itself here.** Sending every question to `gpt-6-luna` passed the same 20 cases at about one eighth of the routed cost. Whether routing helps on harder questions is untested.
- **The Docker image has not been built.** Docker was not installed on the development machine.
- **Retrieval is lexical** and misses the key section for Q3 on the first search. The model recovered with its extra search in every saved run.
- **Data coverage is limited to six query shapes.**

**Keys and cost.** Live testing used API keys I created for it. The keys are not in the repository, in the prompts, in the saved results or in the logs. The second round of testing was capped at $5 on the key and used about $1.25 by the assistant's estimate from reported token counts.
