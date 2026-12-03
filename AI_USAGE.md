# AI_USAGE.md

I designed the architecture and wrote the build prompt that specifies the system. An AI coding assistant then built the system to those requirements, and I directed changes as I used it. At my instruction the assistant also wrote the final wording of the documents, including this one.

## AI Tools Used

- **Claude Code (Anthropic), model Claude Fable 5.2, in VS Code.** Built the repository from my prompt: code, tests, evaluation and documents.
- **An AI chat assistant.** A sounding board while I designed the architecture, and help with wording the build prompt.
- **OpenAI API** (`gpt-6-luna`, `gpt-6.1-terra`, `gpt-6.2-sol`, `gpt-6.2-astra`). Part of the product, not a development aid.

## Where AI Helped

- **Implementation.** All of the code: retrieval, data loading, the six operations, prompts, the workflow, the server, the page and the Docker files.
- **API research.** Looking up the Decisions API, model IDs, prices and schema rules in current documentation.
- **Tests and evaluation.** The mocked test suite, the ten additional test questions, the expected answers and the evaluation runner.
- **Running the evaluation.** The live runs through the page, the four single-model baselines, and the reading of the answers.
- **Diagnosis and fixes** for what the live runs showed.
- **Documentation.**

## Where You Disagreed With Or Overrode AI

- **Every question goes through a model.** The chat assistant proposed answering some questions with fixed code paths. I judged that too complicated and required a model call for every question.
- **A simpler workflow.** I did not accept the first proposed flow and had it reduced to one sequence: search, route, answer, with one round of tools.
- **The API key stays on the main page**, supplied by whoever runs the tool.
- **The page design.** I rejected the coding assistant's first design and had it rebuilt as a search-engine style page in the Powerfleet green.
- **Extras removed.** I had a Paste button, a footer, a search button and other additions taken out, and moved the key field to the bottom of the page.
- **Testing through the page.** The assistant first evaluated by calling the code directly. I required the live evaluation to go through the page, as an evaluator would use it, with a $5 spending cap.
- **Launch and delivery.** I required the browser to open by itself and a Docker option.

Corrections the assistant made to its own work are in `EVALUATION.md`. The main one is the tool schema that forced the model to invent a region filter.

## Independent Design Decisions

- **Architecture.** Retrieval first, then routing, then answering, orchestrated with LangGraph.
- **The model never touches the data.** Documents are reached through BM25 and the structured data through a local query tool.
- **Cost control by routing.** A Decisions API call picks the model by question complexity, and it sees the retrieval results and table metadata so it can judge well.
- **Interface.** A search-style page with sample questions, a loading state, and the key supplied in the page.
- **Fixed operations over model-written SQL.** My first idea was model-written SQL in a loop. The chat assistant suggested fixed, typed operations and a call budget. I adopted both and made them requirements in the prompt.

The assistant chose the implementation details: BM25 tuning, the wording of prompts and test questions, and the code structure.

## Confidence And Limitations

**Confident:**

- Data handling and the six operations, which are tested against independently derived values.
- The final live run: 20 of 20 cases pass through the page.

**Weak:**

- **Verification was done by the AI assistant.** It ran the tests and live runs and read the answers. My own checking was hands-on use of the page.
- **The 20 of 20 is a development-set result.** The fixes were developed against the same 20 questions, and each configuration was run once.
- **Routing, my own idea, did not pay for itself.** The cheapest model alone passed the same cases at about one eighth of the cost.
- **Docker is untested.**
- **Data coverage is limited** to six query shapes.
