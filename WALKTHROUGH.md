# Walkthrough

The written equivalent of the 5 to 8 minute video.

## 1. How the system works

Aura is one web page and one Python process. `python -m aura` opens the page. Paste an OpenAI key at the bottom and ask a question.

I will follow one real question from the final live run: **"Why did asset A104 trigger a battery alert three times between 2026-03-10 and 2026-03-12?"**

1. **Search.** BM25 runs locally and returns the four sections of `battery_alerts.md`, including the 11.8 V threshold.
2. **Route.** One Decisions API call to `gpt-6-luna` picks the model. It sees the question, the excerpts and a summary of the tables. It chose `gpt-6.2-sol`.
3. **First model call.** The model has no database access. It can only name an operation and fill in typed arguments:
   ```
   asset_battery_alerts({"asset_id":"A104","start_date":"2026-03-10","end_date":"2026-03-12"})
   ```
4. **Local tool.** Python checks the arguments and runs SQL that I wrote. It returns three alerts (11.6, 11.5 and 11.4 V) and one gap: there are no daily metrics for 2026-03-12.
5. **Second model call.** The rows go back to the same model once. The answer listed the three alerts against the threshold and ended: "The timing is consistent with a weak battery or ongoing electrical draw while parked, but the records don't establish the physical cause."
6. **Check and show.** Aura keeps only citations that were really supplied, then shows the answer, the sources, the rows, the model and the cost. This turn made three API calls, took 11.7 seconds and cost under one cent.

Three variations:

- **A plain ranking or list** skips step 5. Code renders the rows, so the numbers cannot be reworded.
- **A vague request** such as "Show me the problem assets." comes back as a clarifying question with a reply box.
- **A request that is not about the documents or the data** can be refused by the router. Then no model is called and the page shows "Request declined".

## 2. One design trade-off: fixed operations instead of model-written SQL

My first idea was to let the model write SQL and loop until it had an answer. I chose six fixed operations with typed arguments instead.

- **What it buys.** The data fixes cannot be skipped, each query is tested against values I derived separately, there is nothing to inject, and each operation reports when a date is outside the data.
- **What it costs.** Coverage. "What is the average engine hours by region?" gets a limitation, not an answer.

For a small system with known question types I think that is the right side of the trade. In production I would add one guarded aggregate operation before I would allow free-form SQL.

## 3. One failure case: a wrong ranking that I first blamed on the model

"Which 5 assets had the highest idle time on 2026-03-11?" has the answer A110, A102, A105, A107, A101. In the first live run the model requested the ranking with `region: "North"`. Nobody had mentioned North. Aura showed the top five for North only. Every number was real and the answer was wrong.

Rankings are rendered by code with no second model call, so nothing downstream could notice the wrong scope.

I first treated it as a weak model inventing an argument, and added a rule in code to drop a region the user never named. Then the larger models did the same thing. The real cause was my tool schema: the list of allowed region values did not include `null`, so no model could leave the filter empty. I fixed the schema and kept the code rule as a second defence.

The lesson: when a model misuses a tool, check what the tool definition allows before rewording the prompt.

## 4. The first change for production: decide whether the router earns its place

I measured routing by running the 20 evaluation cases five ways:

| Configuration | Passed | Estimated cost |
|---|---|---|
| Routed | 20 of 20 | $0.059 |
| Always `gpt-6-luna` | 20 of 20 | $0.007 |
| Always `gpt-6.2-astra` | 20 of 20 | $0.638 |

Routing was far cheaper than always using a large model. It was also eight times more expensive than the cheapest model, which passed every case. On this evidence the router adds cost without adding correctness.

So the first thing I would do is collect real user questions, including ones the cheapest model gets wrong, and repeat the comparison. If the cheapest model holds up, I would remove the router. If not, I would rewrite the routing rules around the failures actually seen.

After that: move the API key into server-side secret storage and make conversation state persistent.
