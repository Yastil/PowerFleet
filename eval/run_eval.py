"""Run every evaluation case through the same workflow the browser uses.

    python -m eval.run_eval                              live run; prompts for the key (input hidden)
    python -m eval.run_eval --ui                         the same run, driven through the real page in headless Chrome
    python -m eval.run_eval --cases Q4,E3                a subset (written to eval/results/scratch_*, not kept in Git)
    python -m eval.run_eval --force-model gpt-6-luna     measured baseline: one model for every case, no router
    python -m eval.run_eval --compare                    table comparing the saved live runs
    python -m eval.run_eval --rejudge                    re-apply the checks in expected.json to the saved answers (no API calls)
    python -m eval.run_eval --mock                       plumbing check against tests/fake_openai.py (not a quality result)

Results go to eval/results/<mode>[_forced-<model>].json and .md. The API key is never written.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
REFERENCE_DATE = "2026-03-12"  # fixed "today" for every evaluation run: the day after the last metrics day


def load_cases(only: set[str] | None) -> list[dict]:
    from aura import config
    from aura.questions import load_questions
    import csv

    expected = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    with config.ADDITIONAL_QUESTIONS.open(newline="", encoding="utf-8") as handle:
        why = {row["question_id"]: row["why_it_matters"] for row in csv.DictReader(handle)}
    cases = []
    for item in load_questions():
        if only and item["id"] not in only:
            continue
        cases.append({**item, "why": why.get(item["id"]), "spec": expected[item["id"]]})
    return cases


class BrowserDriver:
    """Ask questions the way an evaluator does: start the server, open the page in headless
    Chrome, paste the key into the API Key field, pick each question from Sample Questions
    (or type it), type clarification replies, and read the result the page received.

    Needs `pip install playwright` and an installed Google Chrome.
    """

    BADGES = {"answer": "Answer", "clarification": "Clarification needed", "limitation": "Evidence limitation",
              "declined": "Request declined"}

    def __init__(self, api_key: str, port: int = 8765, shots: Path | None = None, reference_date: str | None = REFERENCE_DATE):
        from playwright.sync_api import sync_playwright

        env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "AURA_REFERENCE_DATE")}  # the key comes from the page only
        if reference_date:
            env["AURA_REFERENCE_DATE"] = reference_date
        self.shots, self.case_id, self.turn = shots, "", 0
        self.server = subprocess.Popen([sys.executable, "-m", "aura", "--port", str(port), "--no-browser"],
                                       cwd=HERE.parent, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        url = f"http://127.0.0.1:{port}/"
        for _ in range(150):
            try:
                urllib.request.urlopen(url, timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(channel="chrome", headless=True)
        self.page = self.browser.new_page(viewport={"width": 1100, "height": 900},
                                          permissions=["clipboard-read", "clipboard-write"])
        self.page.goto(url)
        # Paste the key as a person would: clipboard, click the field, Cmd/Ctrl+V.
        self.page.evaluate("text => navigator.clipboard.writeText(text)", api_key)
        self.page.get_by_label("API Key").click()
        self.page.keyboard.press("ControlOrMeta+V")
        self.page.evaluate("navigator.clipboard.writeText('')")
        if self.page.get_by_label("API Key").input_value() != api_key:
            raise RuntimeError("The key could not be pasted into the page.")

    def ask(self, question: str | None = None, reply: str | None = None, conversation_id: str | None = None) -> dict:
        page = self.page
        with page.expect_response(lambda response: response.url.endswith("/api/ask"), timeout=300_000) as waiting:
            if reply is not None:
                box = page.get_by_label("Your reply to Aura's question")
                box.fill(reply)
                box.press("Enter")
            else:
                page.get_by_role("button", name="Sample Questions").click()
                sample = page.locator("#samples").get_by_role("button", name=question, exact=True)
                if sample.count():
                    sample.click()
                else:  # not a sample question: type it
                    page.keyboard.press("Escape")
                    page.locator("#question").fill(question)
                    page.locator("#question").press("Enter")
            if page.locator("#result .thinking").inner_text() != "Thinking...":
                raise RuntimeError("The page did not show its loading state.")
        result = waiting.value.json()
        page.wait_for_function("!document.getElementById('result').classList.contains('loading')")
        shown = page.locator("#result .badge").inner_text()
        wanted = "Could not answer" if "error" in result else self.BADGES[result["kind"]]
        if shown != wanted:
            raise RuntimeError(f"The page shows '{shown}' but the server returned '{wanted}'.")
        if self.shots:
            self.turn += 1
            self.shots.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(self.shots / f"{self.case_id}-{self.turn}.png"), full_page=True)
        return result

    def close(self) -> None:
        self.browser.close()
        self.playwright.stop()
        self.server.terminate()


def run_case(ask, case: dict, forced_model: str | None) -> dict:
    """`ask` runs one turn and returns the result dict: a direct call to Aura.ask, or the page."""
    spec, turns = case["spec"], []
    result = ask(question=case["question"])
    turns.append(_turn(case["question"], result))
    for reply in spec.get("replies", []):
        if result.get("error") or result.get("kind") != "clarification":
            break
        result = ask(conversation_id=result["conversation_id"], reply=reply)
        turns.append(_turn(reply, result))

    checks, verdict = judge(spec, turns)
    final = turns[-1]
    costs = [t["estimated_cost_usd"] for t in turns]
    return {
        "id": case["id"], "set": case["set"], "question": case["question"], "why_it_matters": case["why"],
        "expected": spec["expected"], "turns": turns,
        "actual_answer": final.get("text"), "kind": final.get("kind"), "error": final.get("error"),
        "citations": final.get("citations", []),
        "selected_models": [t["selected_model"] for t in turns],
        "operations": [op for t in turns for op in t["operations"]],
        "api_calls": {k: sum(t["api_calls"][k] for t in turns) for k in ("decisions", "responses", "total")},
        "input_tokens": sum(t["input_tokens"] for t in turns), "output_tokens": sum(t["output_tokens"] for t in turns),
        "estimated_cost_usd": None if any(c is None for c in costs) else round(sum(costs), 6),
        "latency_ms": sum(t["latency_ms"] for t in turns),
        "checks": checks, "answer_verdict": verdict,
        "routing": routing_note(spec, final["selected_model"], forced_model),
    }


def _turn(user_input: str, result: dict) -> dict:
    route = result.get("route") or {}
    return {
        "input": user_input, "kind": result.get("kind"), "text": result.get("text"), "error": result.get("error"),
        "citations": result.get("citations", []),
        "selected_model": route.get("selected_model"), "router_confidence": route.get("confidence"),
        "router_probabilities": route.get("probabilities"), "router_bypassed": bool(route.get("forced")),
        "rendered_directly": result["rendered_directly"],
        "retrieved_sections": [f"{e['source']} > {e['heading']}" for e in result["evidence"]["excerpts"]],
        "operations": [
            {"name": op["name"], "arguments": op["arguments"], "row_count": op["result"].get("row_count"),
             "gaps": op["result"].get("gaps"), "error": op["result"].get("error")}
            for op in result["evidence"]["operations"]
        ],
        "api_calls": result["usage"]["api_calls"], "input_tokens": result["usage"]["input_tokens"],
        "output_tokens": result["usage"]["output_tokens"], "estimated_cost_usd": result["usage"]["estimated_cost_usd"],
        "calls": result["usage"]["calls"], "latency_ms": result["latency_ms"],
    }


def judge(spec: dict, turns: list[dict]) -> tuple[list[dict], str]:
    """Automatic checks on the final answer. PASS means every hard check held; REVIEW means
    a pattern that needs a human look was present; FAIL means a hard check did not hold."""
    final, checks = turns[-1], []

    def check(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    if final.get("error"):
        check("completed without error", False, final["error"]["message"])
        return checks, "ERROR"
    text = (final["text"] or "").replace("\u2019", "'").replace("\u2018", "'")  # models write typographic apostrophes
    if spec.get("first_kind"):
        check(f"first turn is a {spec['first_kind']}", turns[0]["kind"] == spec["first_kind"], f"got {turns[0]['kind']}")
    check(f"kind is one of {spec['kinds']}", final["kind"] in spec["kinds"], f"got {final['kind']}")
    if final["kind"] == "clarification":
        check("asks a question", "?" in text)
    else:
        for group in spec.get("must_include", []):
            check(f"mentions {' | '.join(group)}", any(re.search(p, text, re.I) for p in group))
        cited = {c["source"] for c in final["citations"]}
        for source in spec.get("must_cite", []):
            check(f"cites {source}", source in cited, f"cited {sorted(cited)}")
        wanted = spec.get("operations_any")
        if wanted:
            ran = {op["name"] for t in turns for op in t["operations"] if not op["error"]}
            check(f"ran one of {wanted}", bool(ran & set(wanted)), f"ran {sorted(ran)}")
    for turn in turns:
        calls = turn["api_calls"]
        check("within budget (1 Decisions, 2 Responses per turn)", calls["decisions"] <= 1 and calls["responses"] <= 2, str(calls))
    flagged = [p for p in spec.get("flag_if_present", []) if re.search(p, text, re.I)]
    if not all(c["passed"] for c in checks):
        return checks, "FAIL"
    if flagged:
        checks.append({"check": "needs human review", "passed": True, "detail": f"matched {flagged}"})
        return checks, "REVIEW"
    return checks, "PASS"


def routing_note(spec: dict, selected: str | None, forced_model: str | None) -> dict:
    """Model selection is reported on its own: it does not change the answer verdict."""
    from aura import config

    policy = spec["policy_model"]
    if forced_model or selected not in config.MODEL_IDS:
        relation = "router bypassed" if forced_model else "no model selected"
    else:
        gap = config.MODEL_IDS.index(selected) - config.MODEL_IDS.index(policy)
        relation = "as anticipated" if gap == 0 else ("cheaper than anticipated" if gap < 0 else "more expensive than anticipated")
    return {"selected_model": selected, "anticipated_model": policy, "relation": relation}


def write_report(path: Path, run: dict) -> None:
    cases, summary = run["cases"], run["summary"]
    live = run["mode"] == "live"
    lines = [f"# Aura evaluation results: {run['label']}", ""]
    lines.append("**LIVE RUN against the OpenAI API.**" if live else
                 "**MOCK RUN against tests/fake_openai.py. This checks plumbing only. The answers come from a keyword script, "
                 "so the verdicts below say nothing about real answer quality or real routing.**")
    lines += ["", f"- Run at: {run['run_at']} (UTC)", f"- Driven through: {run.get('driver', 'a direct call to the workflow')}",
              f"- Reference date injected for relative dates: {run['reference_date']}",
              f"- Router: {'bypassed, every case forced to ' + run['forced_model'] if run['forced_model'] else 'Decisions API (gpt-6-luna)'}",
              f"- Cases: {summary['cases']} | PASS {summary['PASS']} | REVIEW {summary['REVIEW']} | FAIL {summary['FAIL']} | ERROR {summary['ERROR']}",
              f"- API calls: {summary['api_calls']['decisions']} Decisions + {summary['api_calls']['responses']} Responses",
              f"- Tokens: {summary['input_tokens']} in, {summary['output_tokens']} out",
              f"- Estimated cost (published prices x measured tokens, Decisions calls included): "
              f"{'$%.5f' % summary['estimated_cost_usd'] if summary['estimated_cost_usd'] is not None else 'not available'}",
              f"- Models selected: {summary['models_selected']}",
              f"- Routing against the anticipated tier: {summary['routing']}", "",
              "The answer verdict is automatic (pattern, citation and operation checks) and is separate from model selection.", "",
              "| Case | Answer verdict | Kind | Model | Routing vs anticipated | Operations | API calls | Tokens in/out | Est. cost | Latency |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for c in cases:
        ops = ", ".join(op["name"] for op in c["operations"]) or "none"
        cost = "n/a" if c["estimated_cost_usd"] is None else f"${c['estimated_cost_usd']:.5f}"
        lines.append(f"| {c['id']} | {c['answer_verdict']} | {c['kind'] or 'error'} | {' -> '.join(m or 'n/a' for m in c['selected_models'])} | "
                     f"{c['routing']['relation']} ({c['routing']['anticipated_model']}) | {ops} | "
                     f"{c['api_calls']['decisions']}D + {c['api_calls']['responses']}R | {c['input_tokens']}/{c['output_tokens']} | {cost} | {c['latency_ms'] / 1000:.1f} s |")
    for c in cases:
        lines += ["", f"## {c['id']}: {c['question']}", ""]
        if c["why_it_matters"]:
            lines += [f"*Why this case matters:* {c['why_it_matters']}", ""]
        lines += [f"**Expected:** {c['expected']}", ""]
        for number, turn in enumerate(c["turns"], start=1):
            if len(c["turns"]) > 1:
                lines += [f"**Turn {number} input:** {turn['input']}", ""]
            if turn["error"]:
                lines += [f"**Error ({turn['error']['code']}):** {turn['error']['message']}", ""]
                continue
            lines += [f"**Actual ({turn['kind']}, {turn['selected_model']}"
                      f"{', rows rendered directly' if turn['rendered_directly'] else ''}):**", "",
                      *[f"> {line}" for line in (turn["text"] or "").splitlines()], ""]
            cited = "; ".join(f"{x['source']}" + (f" > {x['section']}" if x["section"] else "") for x in turn["citations"]) or "none"
            lines += [f"- Cited evidence: {cited}", f"- Sections retrieved by BM25: {'; '.join(turn['retrieved_sections']) or 'none'}"]
            for op in turn["operations"]:
                outcome = f"error: {op['error']}" if op["error"] else f"{op['row_count']} row(s)"
                lines.append(f"- Operation: `{op['name']}({json.dumps(op['arguments'])})` -> {outcome}")
            lines.append("")
        failed = [f"{x['check']}" + (f" ({x['detail']})" if x["detail"] else "") for x in c["checks"] if not x["passed"]]
        review = [x["detail"] for x in c["checks"] if x["check"] == "needs human review"]
        lines.append(f"**Answer verdict: {c['answer_verdict']}**" + (f". Failed: {'; '.join(failed)}" if failed else "")
                     + (f". Review: {'; '.join(review)}" if review else ""))
        lines.append(f"**Model selection:** {c['routing']['relation']} (selected {c['routing']['selected_model']}, anticipated {c['routing']['anticipated_model']})")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def compare() -> None:
    """Side-by-side table of the saved live runs: answer verdict and estimated cost per case."""
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RESULTS.glob("live*.json"))]
    # The routed run first, then the fixed-model runs from cheapest to most expensive.
    runs.sort(key=lambda r: (r["forced_model"] is not None, r["summary"]["estimated_cost_usd"] or 0))
    if len(runs) < 2:
        sys.exit("Need the routed live run and at least one --force-model live run in eval/results/ to compare.")
    ids = [c["id"] for c in runs[0]["cases"]]
    lines = ["# Routed run versus fixed-model baselines (live, measured)", "",
             "Each cell is: answer verdict, estimated cost. Costs use published prices and the token counts each run reported. "
             "The routed run includes its Decisions calls; forced runs make none.", "",
             "| Case | " + " | ".join(r["label"] for r in runs) + " |", "|---|" + "---|" * len(runs)]
    for case_id in ids:
        cells = []
        for run in runs:
            case = next((c for c in run["cases"] if c["id"] == case_id), None)
            cost = "n/a" if not case or case["estimated_cost_usd"] is None else f"${case['estimated_cost_usd']:.5f}"
            cells.append(f"{case['answer_verdict']}, {cost}" + (f" ({case['selected_models'][-1]})" if case and not run["forced_model"] else "") if case else "not run")
        lines.append(f"| {case_id} | " + " | ".join(cells) + " |")
    totals = []
    for run in runs:
        s = run["summary"]
        cost = "n/a" if s["estimated_cost_usd"] is None else f"${s['estimated_cost_usd']:.5f}"
        totals.append(f"{s['PASS']} PASS / {s['REVIEW']} REVIEW / {s['FAIL']} FAIL / {s['ERROR']} ERROR, {cost}")
    lines.append("| **Total** | " + " | ".join(totals) + " |")
    path = RESULTS / "live_comparison.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {path.relative_to(HERE.parent)}")


def rejudge() -> None:
    """Re-apply the current checks to answers already saved. Used after a check is corrected,
    for example when a right answer was worded in a way the pattern did not allow for."""
    expected = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    for path in sorted(RESULTS.glob("live*.json")):
        run = json.loads(path.read_text(encoding="utf-8"))
        changed = []
        for case in run["cases"]:
            checks, verdict = judge(expected[case["id"]], case["turns"])
            if verdict != case["answer_verdict"]:
                changed.append(f"{case['id']} {case['answer_verdict']} -> {verdict}")
            case["checks"], case["answer_verdict"] = checks, verdict
        for verdict in ("PASS", "REVIEW", "FAIL", "ERROR"):
            run["summary"][verdict] = sum(c["answer_verdict"] == verdict for c in run["cases"])
        path.write_text(json.dumps(run, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        write_report(path.with_suffix(".md"), run)
        print(f"{path.name}: {', '.join(changed) or 'no verdict changed'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mock", action="store_true", help="use the local mock instead of the OpenAI API")
    parser.add_argument("--ui", action="store_true", help="drive the real page in headless Chrome (needs playwright and Chrome)")
    parser.add_argument("--shots", help="with --ui: folder for a screenshot of each result")
    parser.add_argument("--cases", help="comma-separated case IDs, e.g. Q4,E3")
    parser.add_argument("--force-model", help="bypass the router and use this model for every case")
    parser.add_argument("--compare", action="store_true", help="compare the saved live runs and exit")
    parser.add_argument("--rejudge", action="store_true", help="re-apply the checks to the saved live answers and exit")
    args = parser.parse_args()
    if args.compare:
        return compare()
    if args.rejudge:
        return rejudge()
    if args.ui and args.force_model:
        sys.exit("--force-model bypasses the router, which the page cannot do. Run baselines without --ui.")

    if args.mock:
        from tests import fake_openai

        os.environ["AURA_OPENAI_BASE_URL"] = fake_openai.start_in_thread()
        api_key = fake_openai.VALID_KEY
    else:
        os.environ.pop("AURA_OPENAI_BASE_URL", None)
        api_key = os.environ.get("OPENAI_API_KEY") or getpass.getpass("OpenAI API key (input is hidden): ")
        if not api_key.strip():
            sys.exit("No key entered.")

    driver = None
    if args.ui:
        driver = BrowserDriver(api_key, shots=Path(args.shots) if args.shots else None)
        ask = driver.ask
    else:
        from aura.graph import Aura

        aura = Aura()

        def ask(**turn):
            return aura.ask(api_key=api_key, reference_date=REFERENCE_DATE, forced_model=args.force_model, **turn)

    cases = load_cases(set(args.cases.split(",")) if args.cases else None)
    mode = "mock" if args.mock else "live"
    label = ("scratch_" if args.cases else "") + mode + (f"_forced-{args.force_model}" if args.force_model else "")
    results = []
    for case in cases:
        if driver:
            driver.case_id, driver.turn = case["id"], 0
        outcome = run_case(ask, case, args.force_model)
        for wait in (30, 60):  # a per-minute rate limit clears by itself; a daily cap or missing credit does not
            if args.mock or not outcome["error"] or outcome["error"]["code"] != "rate_limited":
                break
            print(f"      rate limited, retrying {outcome['id']} in {wait} s")
            time.sleep(wait)
            outcome = run_case(ask, case, args.force_model)
        results.append(outcome)
        print(f"{outcome['id']:>4}  {outcome['answer_verdict']:<6}  {(outcome['selected_models'][-1] or 'n/a'):<14} "
              f"{outcome['api_calls']['total']} calls  {outcome['latency_ms'] / 1000:5.1f} s  {case['question'][:60]}")
        if outcome["error"] and outcome["error"]["code"] in ("invalid_api_key", "insufficient_quota"):
            print(f"Stopping: {outcome['error']['message']}")
            break
    if driver:
        driver.close()

    costs = [c["estimated_cost_usd"] for c in results]
    relations: dict[str, int] = {}
    models: dict[str, int] = {}
    for c in results:
        relations[c["routing"]["relation"]] = relations.get(c["routing"]["relation"], 0) + 1
        for model in c["selected_models"]:
            models[model or "n/a"] = models.get(model or "n/a", 0) + 1
    run = {
        "mode": mode, "label": label, "forced_model": args.force_model, "reference_date": REFERENCE_DATE,
        "driver": "the browser page in headless Chrome (key pasted into the page, questions picked from Sample Questions)"
                  if args.ui else "a direct call to the workflow (Aura.ask)",
        "run_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "summary": {
            "cases": len(results), **{v: sum(c["answer_verdict"] == v for c in results) for v in ("PASS", "REVIEW", "FAIL", "ERROR")},
            "api_calls": {k: sum(c["api_calls"][k] for c in results) for k in ("decisions", "responses", "total")},
            "input_tokens": sum(c["input_tokens"] for c in results), "output_tokens": sum(c["output_tokens"] for c in results),
            "estimated_cost_usd": None if any(c is None for c in costs) else round(sum(costs), 6),
            "models_selected": models, "routing": relations,
        },
        "cases": results,
    }
    text = json.dumps(run, indent=2, ensure_ascii=False)
    if api_key in text:  # belt and braces: never write the key to disk
        sys.exit("Refusing to write results: the API key appeared in the output.")
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{label}.json").write_text(text + "\n", encoding="utf-8")
    write_report(RESULTS / f"{label}.md", run)
    s = run["summary"]
    print(f"\n{label}: {s['PASS']} PASS, {s['REVIEW']} REVIEW, {s['FAIL']} FAIL, {s['ERROR']} ERROR of {s['cases']} "
          f"| results in eval/results/{label}.md and .json")
    if args.mock:
        print("Mocked run: the answers are canned text from tests/fake_openai.py, so FAIL verdicts are expected and say "
              "nothing about answer quality. What this run checks is that every case completes (0 ERROR).")


if __name__ == "__main__":
    main()
