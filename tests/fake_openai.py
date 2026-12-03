"""A local stand-in for the two OpenAI endpoints Aura calls. TEST USE ONLY.

It is a keyword-driven script, not a model: it exists so the workflow, the server and the
page can be exercised end to end without a key or network. Nothing it returns says
anything about real answer quality or real routing.

    python -m tests.fake_openai --port 8799
    AURA_OPENAI_BASE_URL=http://127.0.0.1:8799/v1 python -m aura
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

VALID_KEY = "sk-test-valid-key-0000"
LUNA_ONLY_KEY = "sk-test-luna-only-0000"  # a project without access to the larger models
NO_CREDIT_KEY = "sk-test-no-credit-0000"  # an account with no paid credit: only gpt-6-luna answers
REGIONS = ["North", "South", "East", "West"]

app = FastAPI()
calls: list[dict] = []  # every request received, for assertions
overrides: dict = {}  # tests may set "choice", "answer_type", "always_clarify" or "calls" (the operations to request)


def _error(status: int, message: str, code: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": "invalid_request_error", "param": None, "code": code}}, status_code=status)


def _authorise(request: Request) -> tuple[str, JSONResponse | None]:
    key = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if key not in (VALID_KEY, LUNA_ONLY_KEY, NO_CREDIT_KEY):
        return key, _error(401, f"Incorrect API key provided: {key[:6]}***. You can find your API key at https://platform.openai.com/account/api-keys.", "invalid_api_key")
    return key, None


def _section(block: str, title: str) -> str:
    match = re.search(rf"^{re.escape(title)}\n(.*?)(?=\n\n[A-Z][A-Z ()]+|\Z)", block, re.S | re.M)
    return match.group(1).strip() if match else ""


def _usage(request_body: dict, output: str) -> dict:
    sent = len(json.dumps(request_body)) // 4
    return {"input_tokens": sent, "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens": len(output) // 4, "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": sent + len(output) // 4}


@app.post("/v1/decisions")
async def decisions(request: Request):
    body = await request.json()
    calls.append({"path": "decisions", "body": body})
    _key, denied = _authorise(request)
    if denied:
        return denied
    question = body["questions"][0]
    values = [c["value"] for c in question["choices"]]
    if question["type"] != "choice" or len(values) < 2:
        return _error(400, "Invalid question.", "invalid_request")
    if overrides.get("answer_type") == "refusal":
        answers = [{"type": "refusal", "name": question.get("name")}]
    else:
        asked = _section(body["input"], "QUESTION").lower()
        if overrides.get("choice"):
            choice = overrides["choice"]
        elif re.search(r"pattern|maintenance|prioriti", asked):
            choice = "gpt-6.2-astra"
        elif re.search(r"\bwhy\b|summari", asked):
            choice = "gpt-6.2-sol"
        elif re.search(r"check first|troubleshoot", asked):
            choice = "gpt-6.1-terra"
        else:
            choice = "gpt-6-luna"
        answers = [{"type": "choice", "name": question.get("name"), "choice": choice, "confidence": 0.9,
                    "probabilities": [{"value": v, "probability": 0.9 if v == choice else round(0.1 / (len(values) - 1), 4)} for v in values]}]
    return {"model": body["model"], "answers": answers, "usage": {**_usage(body, ""), "output_tokens": 0}}


def _first_call(evidence: str, allow_clarification: bool) -> dict:
    """Scripted behaviour for the first Responses call: request operations, clarify or answer."""
    question = _section(evidence, "QUESTION")
    conversation = _section(evidence, "CONVERSATION")
    replies = " ".join(re.findall(r"User replied: (.*)", conversation))
    text = f"{question} {replies}".lower()
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    region = next((r for r in REGIONS if r.lower() in text), None)
    asset = re.search(r"\ba-?\d{3}\b", text)
    asset_id = asset.group(0).upper() if asset else None

    if overrides.get("always_clarify") and allow_clarification:
        return {"reply": {"kind": "clarification", "text": "[mock] Which asset do you mean?", "citations": []}}
    if overrides.get("calls"):
        return {"calls": overrides["calls"]}
    if "problem assets" in text and not replies and allow_clarification:
        return {"reply": {"kind": "clarification", "text": "[mock] Which signal and which date do you mean?", "citations": []}}
    if "idle" in text and dates:
        limit = re.search(r"\b(\d{1,2}) assets", text)
        return {"calls": [("top_idle_assets", {"date": dates[0], "limit": int(limit.group(1)) if limit else 5, "region": region})]}
    if "zero trips" in text and dates:
        return {"calls": [("zero_trip_assets", {"region": region, "date": dates[0]})]}
    if "battery" in text and asset_id and dates:
        return {"calls": [("asset_battery_alerts", {"asset_id": asset_id, "start_date": dates[0], "end_date": dates[-1]}),
                          ("search_docs", {"query": "low battery threshold common causes"})]}
    if ("refrigerated" in text or "temperature" in text) and dates:
        return {"calls": [("refrigerated_temperature", {"region": region, "date": dates[0], "asset_id": asset_id})]}
    if "maintenance" in text or "patterns" in text:
        return {"calls": [("maintenance_follow_up", {"start_date": "2026-03-10", "end_date": "2026-03-12", "region": region})]}
    cited = re.findall(r"^\[\d+\] file: (\S+) \| heading: (.*?) \| status: (\w+)", evidence, re.M)
    if not cited:
        return {"reply": {"kind": "limitation", "text": "[mock] The documentation supplied does not cover this.", "citations": []}}
    source, heading, _status = cited[0]
    return {"reply": {"kind": "answer", "text": f"[mock] Answer drawn from {source}, section {heading}.",
                      "citations": [{"source": source, "section": heading}, {"source": "invented.md", "section": "Nowhere"}]}}


def _second_call(outputs: list[dict]) -> dict:
    results = [json.loads(item["output"]) for item in outputs]
    lines, citations = ["[mock] Explanation of the operation results:"], []
    for result in results:
        if "error" in result:
            lines.append(f"- {result['tool']} could not run: {result['error']}")
            continue
        lines.append(f"- {result['tool']}: {result['row_count']} row(s); gaps: {'; '.join(result['gaps']) or 'none'}")
        citations += [{"source": s, "section": None} for s in result["sources"] if s.endswith(".csv")]
        if result["tool"] == "search_docs":
            citations += [{"source": row["source"], "section": row["heading"]} for row in result["rows"]]
    usable = any("error" not in r for r in results)
    return {"reply": {"kind": "answer" if usable else "limitation", "text": "\n".join(lines), "citations": citations}}


@app.post("/v1/responses")
async def responses(request: Request):
    body = await request.json()
    calls.append({"path": "responses", "body": body})
    await asyncio.sleep(float(os.environ.get("FAKE_OPENAI_DELAY", "0")))  # lets the browser check see the loading state
    key, denied = _authorise(request)
    if denied:
        return denied
    model = body["model"]
    if key == NO_CREDIT_KEY and model != "gpt-6-luna":
        return JSONResponse({"error": {"message": "You have no credits remaining. Add credits to continue using the API.",
                                       "type": "insufficient_quota", "param": None, "code": "credit_balance_exhausted"}}, status_code=429)
    if key == LUNA_ONLY_KEY and model != "gpt-6-luna":
        return _error(404, f"The model `{model}` does not exist or you do not have access to it.", "model_not_found")

    # Reject request shapes the real API would reject, so the mock cannot hide a malformed call.
    for tool in body.get("tools", []):
        parameters = tool["parameters"]
        if not tool.get("strict") or parameters.get("additionalProperties") is not False \
                or sorted(parameters["required"]) != sorted(parameters["properties"]):
            return _error(400, f"Invalid schema for function '{tool['name']}'.", "invalid_function_parameters")
    text_format = body.get("text", {}).get("format", {})
    if text_format.get("type") != "json_schema" or not text_format.get("strict"):
        return _error(400, "text.format must be a strict json_schema.", "invalid_request")
    items = body["input"]
    call_ids = {i["call_id"] for i in items if i.get("type") == "function_call"}
    outputs = [i for i in items if i.get("type") == "function_call_output"]
    if {o["call_id"] for o in outputs} != call_ids:
        return _error(400, "No tool output found for function call.", "invalid_request")

    allow_clarification = "clarification" in text_format["schema"]["properties"]["kind"]["enum"]
    plan = _second_call(outputs) if outputs else _first_call(items[0]["content"], allow_clarification)
    if "calls" in plan and body.get("tool_choice") == "none":
        return _error(400, "Tools were requested although tool_choice is none.", "invalid_request")
    number = len(calls)
    if "calls" in plan:
        output = [{"type": "function_call", "id": f"fc_{number}_{i}", "call_id": f"call_{number}_{i}", "name": name,
                   "arguments": json.dumps(arguments), "status": "completed"} for i, (name, arguments) in enumerate(plan["calls"])]
        text = ""
    else:
        text = json.dumps(plan["reply"])
        output = [{"type": "message", "id": f"msg_{number}", "role": "assistant", "status": "completed",
                   "content": [{"type": "output_text", "text": text, "annotations": []}]}]
    return {"id": f"resp_{number}", "object": "response", "created_at": 0, "status": "completed", "model": model,
            "output": output, "parallel_tool_calls": True, "tool_choice": body.get("tool_choice", "auto"),
            "tools": body.get("tools", []), "usage": _usage(body, text or json.dumps(output))}


def start_in_thread() -> str:
    """Serve the mock on a free localhost port in a background thread; return its base URL."""
    import socket
    import threading
    import time

    import uvicorn

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    return f"http://127.0.0.1:{port}/v1"


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8799)
    uvicorn.run(app, host="127.0.0.1", port=parser.parse_args().port, log_level="warning")
