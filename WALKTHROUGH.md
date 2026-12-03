# Walkthrough

The written equivalent of the 5 to 8 minute video. It covers how the system works, one design trade-off, one failure case, and the first change I would make for production.

## 1. How the system works

Aura is one web page and one Python process. `python -m aura` starts it and opens http://127.0.0.1:8000 in the browser. Paste an OpenAI key into the field at the top right and ask a question.

I will follow one question through: **"Why did asset A104 trigger a battery alert three times between 2026-03-10 and 2026-03-12?"**

**Before any question arrives.** At startup Aura splits the seven Markdown documents into 22 sections by heading and indexes them with BM25. Each section keeps its filename, its heading and whether its document is current or superseded. Aura also loads the three CSVs into an in-memory SQLite database. While loading, it fixes the two defects the input pack warns about: the legacy ID `A-108` is normalised to `A108`, and the duplicated alert row is collapsed, so 15 rows become 14 events. Blank numbers are stored as missing, not as zero. From the loaded database it builds a short metadata summary: tables, joins, units, the date coverage of each table, and those caveats.

**Step 1: search.** BM25 runs locally on the question. Here it returns all four sections of `battery_alerts.md`, including the 11.8 V threshold and the list of common causes.

**Step 2: route.** Aura makes one Decisions API call to `gpt-6-luna`. The input is the question, the excerpts and the metadata. The single question is "which model should answer?", with four fixed choices from `gpt-6-luna` to `gpt-6.2-astra` and a description of what each is for. The instruction is to pick the least expensive model likely to answer accurately. Because retrieval has already run, the router can see how much work is left.

In the live run the router chose `gpt-6.2-sol` for this question. OpenAI then refused the call because the account had no credit, so steps 3 to 5 describe what the tested code does with this question, not a live transcript. Live transcripts of eleven other questions are in `eval/results/live.md`.

**Step 3: first model call.** The chosen model receives the same evidence plus six tool definitions. It has no database access. It can only name an operation and fill in typed arguments. For this question the right request is:

```
asset_battery_alerts({"asset_id":"A104","start_date":"2026-03-10","end_date":"2026-03-12"})
```

**Step 4: local tools.** A Python handler checks the arguments (the asset is in the registry, the dates are real, the range is ordered) and binds them to a SQL statement that I wrote. The result comes back as rows plus units, filters, source files and gaps. Here the rows are three alerts at 02:14, 02:09 and 02:21 with readings of 11.6, 11.5 and 11.4 V. The gap is important: there are no daily metrics for 2026-03-12, so the daily minimum voltage for the third night is unknown even though an alert exists.

**Step 5: second model call.** Because these rows need interpreting, they go back to the same model once, with no further tools allowed. The answer should confirm the count of three, show the readings against the 11.8 V threshold, note the similar overnight times, and present a weak battery or parasitic draw as what the documentation suggests, not as a proven cause.

**Step 6: check and show.** Aura keeps a citation only if that section or file was actually given to the model, then shows the answer, the sources, the rows, the model used, the number of API calls and the cost estimate.

Two variations matter:

- **A ranking or list** such as "Which 5 assets had the highest idle time on 2026-03-11?" skips step 5. Code renders the rows directly, so the numbers cannot be reworded.
- **A vague request** such as "Show me the problem assets." is meant to come back as a clarifying question with a reply box. The reply starts a new turn from step 1, with the original question kept. Five clarifying questions is the limit. (Live, the cheapest model answered this one with an assumption instead of asking; I tightened the instruction afterwards and have not yet re-run it.)

The page and the evaluation runner call the same function, so what I evaluate is what the user gets.

## 2. One design trade-off: fixed operations instead of model-written SQL

My first idea was to let the model write SQL and loop until it had an answer. I chose six fixed operations with typed arguments instead.

What that buys:

- **The data fixes cannot be skipped.** Deduplication, ID normalisation and missing-value handling live in the loader and the queries. A model writing its own SQL against the raw rows would count three alerts for A108 where there are two.
- **Each query is tested** against rows I derived separately from the CSVs.
- **No injection surface.** The model supplies values, never SQL text, and the database rejects writes after loading.
- **Honest gaps.** Each operation reports when a date is outside coverage, which free SQL would return as an unexplained empty table.

What it costs: coverage. A reasonable question outside those six shapes, such as average engine hours by region, gets "I cannot answer that from the available operations". For a small assessment with known question types I think that is the right side of the trade. In production I would add one general aggregate operation with allow-listed metrics and groupings before I would allow free-form SQL.

## 3. One failure case: the model invented a filter

This came out of the first live run. Seed question Q4 is "Which 5 assets had the highest idle time on 2026-03-11?". The correct answer is A110, A102, A105, A107, A101.

`gpt-6-luna` requested:

```
top_idle_assets({"date":"2026-03-11","limit":5,"region":"North"})
```

Nobody mentioned North. The `region` argument is optional, and the model filled it with the first value in the list instead of `null`. Aura ran the query as asked and showed the top five in the North region: A110, A102, A101, A103, A108. Every number was real and the answer was wrong.

Two things made this worse than an ordinary model slip:

- **My own shortcut removed the safety net.** Rankings are rendered by code with no second model call, which I chose so the numbers could not be reworded. It also means no model looks at the result, so nothing could notice the scope was wrong.
- **It was systematic.** The same model did it in four of four calls where region was optional: Q4, Q7, E5 (asset A-108 with region East, which returned nothing) and E6.

What I did about it:

- **A rule in code, not in the prompt.** A region filter is applied only if the user's own words name that region. Otherwise Aura drops it, runs the query for all regions and says so in the result. When one asset is named, region is ignored.
- **Clearer wording** in the argument description and the instructions.
- **Three tests** that replay the failing calls.

What I have not done is re-run it live: the account's daily request cap ran out. The code rule is tested and does not depend on the model; the wording change is unverified.

A second, smaller failure is in `EVALUATION.md`: for Q3 the first BM25 search misses the section that holds the answer. Live, the model recovered by making its one extra search.

## 4. The first change for production: measure routing before trusting it

The routing descriptions are my hypothesis about which model each kind of question needs. The first live run gives a little evidence: in three cases the router picked a cheaper model than I expected and the answer was still correct. It does not show that routing is cheaper than always using one mid-priced model once the Decisions call is counted, and the five cases sent to larger models never ran.

So the first thing I would do is run the evaluation set three ways (routed, everything on the cheapest model, everything on the most capable model) and compare verdicts and cost per case. The runner already supports this with `--force-model` and `--compare`. I would then log the router's choice and confidence for every production question, sample the low-confidence ones for review, and re-run the comparison whenever a model, a price or a prompt changes.

Close behind that: move the API key out of the page into server-side secret storage, and replace the in-memory conversation store with a persistent one.
