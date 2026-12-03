"""The only module that talks to OpenAI: one Decisions call and the Responses calls."""
from __future__ import annotations

import json
import re
import time

import openai
from openai import OpenAI

from . import config


class AuraError(Exception):
    """A failure the user can act on. Never carries the API key."""

    def __init__(self, code: str, message: str, stage: str, http_status: int = 502):
        super().__init__(message)
        self.code, self.message, self.stage, self.http_status = code, message, stage, http_status

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "stage": self.stage, "http_status": self.http_status}


class OpenAIGateway:
    """Holds the caller's key for the length of one request. It lives in the LangGraph
    runtime context, which is never written to state, checkpoints or logs."""

    def __init__(self, api_key: str):
        self._secret = api_key
        self._client = OpenAI(
            api_key=api_key,
            base_url=config.openai_base_url(),
            timeout=config.REQUEST_TIMEOUT_SECONDS,
            max_retries=1,
        )

    def __repr__(self) -> str:
        return "OpenAIGateway(api_key=***)"

    # --- routing -----------------------------------------------------------------------
    def choose_model(self, decision_input: str) -> dict:
        """POST /v1/decisions: one fixed-choice question whose answer is the model to use."""
        started = time.perf_counter()
        try:
            decision = self._client.decisions.create(
                model=config.ROUTER_MODEL,
                input=decision_input,
                questions=[
                    {
                        "type": "choice",
                        "name": config.ROUTER_QUESTION_NAME,
                        "instructions": config.ROUTER_INSTRUCTION,
                        "choices": config.MODEL_CHOICES,
                    }
                ],
            )
        except openai.OpenAIError as error:
            raise self._translate(error, "routing", config.ROUTER_MODEL) from None
        answer = next(
            (a for a in decision.answers or [] if getattr(a, "name", None) == config.ROUTER_QUESTION_NAME),
            decision.answers[0] if decision.answers else None,
        )
        if answer is not None and answer.type == "refusal":
            # The router declined the request itself. That is an outcome to show, not a fault to retry.
            return {"selected_model": None, "refused": True, "confidence": None, "probabilities": [],
                    "usage": _usage("decisions", config.ROUTER_MODEL, decision.usage, started)}
        if answer is None or answer.type != "choice":
            raise AuraError(
                "router_no_choice",
                "The router did not choose a model for this request (it returned "
                f"{'no answer' if answer is None else answer.type}). Rephrase the question and try again.",
                "routing",
            )
        if answer.choice not in config.MODEL_IDS:
            raise AuraError(
                "router_invalid_choice",
                f"The router returned '{answer.choice}', which is not one of the four configured models.",
                "routing",
            )
        return {
            "selected_model": answer.choice,
            "confidence": getattr(answer, "confidence", None),
            "probabilities": [
                {"model": p.value, "probability": p.probability} for p in (getattr(answer, "probabilities", None) or [])
            ],
            "usage": _usage("decisions", decision.model or config.ROUTER_MODEL, decision.usage, started),
        }

    # --- answering ---------------------------------------------------------------------
    def respond(self, model: str, instructions: str, input_items: list, tools: list[dict],
                reply_format: dict, allow_tools: bool) -> dict:
        """POST /v1/responses with the model the router chose."""
        started = time.perf_counter()
        try:
            response = self._client.responses.create(
                model=model,
                instructions=instructions,
                input=input_items,
                tools=tools,
                tool_choice="auto" if allow_tools else "none",
                parallel_tool_calls=True,
                text={"format": reply_format},
                max_output_tokens=config.MAX_OUTPUT_TOKENS,
            )
        except openai.OpenAIError as error:
            raise self._translate(error, "answering", model) from None

        output = list(response.output or [])
        function_calls = [
            {"call_id": item.call_id, "name": item.name, "arguments": item.arguments}
            for item in output if item.type == "function_call"
        ]
        refusal = next(
            (part.refusal for item in output if item.type == "message"
             for part in (item.content or []) if part.type == "refusal"),
            None,
        )
        return {
            "function_calls": function_calls if allow_tools else [],
            "text": response.output_text or "",
            "refusal": refusal,
            "incomplete": getattr(response, "status", None) == "incomplete",
            # API-shaped dicts, passed back unchanged with the tool outputs on the second call.
            "output_items": [item.to_dict() for item in output],
            "usage": _usage("responses", model, response.usage, started),
        }

    # --- errors ------------------------------------------------------------------------
    def _translate(self, error: Exception, stage: str, model: str) -> AuraError:
        detail = self._scrub(getattr(error, "message", None) or str(error))
        code = getattr(error, "code", None)
        if isinstance(error, openai.AuthenticationError):
            return AuraError("invalid_api_key",
                             "OpenAI rejected the API key. Correct the key in the API Key field at the bottom of the page, then retry.",
                             stage, 401)
        if isinstance(error, (openai.PermissionDeniedError, openai.NotFoundError)):
            if stage == "routing":
                message = (f"This API key's project cannot use the Decisions API with {model}. Use a key from a project "
                           "that has access to the Decisions API, then retry.")
            else:
                message = (f"The router selected {model}, but this API key's project does not have access to that model. "
                           f"Allow {model} for the project in the OpenAI dashboard, or use a key from a project that has it, then retry.")
            return AuraError("model_access", f"{message} (OpenAI said: {detail})", stage, 403)
        if isinstance(error, openai.RateLimitError):
            if "insufficient_quota" in (code, getattr(error, "type", None)) or code == "credit_balance_exhausted":
                subject = f"The router selected {model}, but the" if stage == "answering" else "The"
                return AuraError("insufficient_quota",
                                 f"{subject} OpenAI account behind this key has no credit available for {model}. Add credit at "
                                 f"https://platform.openai.com/settings/organization/billing, then retry. (OpenAI said: {detail})",
                                 stage, 429)
            return AuraError("rate_limited",
                             f"OpenAI is rate limiting this key for {model}. Wait, then retry. (OpenAI said: {detail})", stage, 429)
        if isinstance(error, openai.APITimeoutError):
            return AuraError("timeout", f"OpenAI did not answer within {int(config.REQUEST_TIMEOUT_SECONDS)} seconds. Retry.", stage, 504)
        if isinstance(error, openai.APIConnectionError):
            return AuraError("network", "Aura could not reach the OpenAI API. Check the network connection, then retry.", stage, 502)
        if isinstance(error, openai.BadRequestError):
            return AuraError("openai_bad_request", f"OpenAI rejected the {stage} request for {model}: {detail}", stage, 502)
        return AuraError("openai_error", f"OpenAI returned an error during {stage} with {model}: {detail}", stage, 502)

    def _scrub(self, text: str) -> str:
        if self._secret:
            text = text.replace(self._secret, "[redacted]")
        text = re.sub(r"sk-[A-Za-z0-9_\-*]{4,}", "[redacted]", text)
        return re.sub(r"\b(org|proj|user)-[A-Za-z0-9]{8,}", r"\1-[redacted]", text)[:500]  # account identifiers


def _usage(api: str, model: str, usage, started: float) -> dict:
    details = getattr(usage, "input_tokens_details", None)
    output_details = getattr(usage, "output_tokens_details", None)
    record = {
        "api": api,
        "model": model,
        "input_tokens": getattr(usage, "input_tokens", None),
        "cached_tokens": getattr(details, "cached_tokens", None),
        "output_tokens": getattr(usage, "output_tokens", None),
        "reasoning_tokens": getattr(output_details, "reasoning_tokens", None),
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }
    record["estimated_cost_usd"] = estimate_cost(record)
    return record


def estimate_cost(record: dict) -> float | None:
    """Published price x measured tokens. None when usage or the price is unknown."""
    prices = config.DECISIONS_PRICE_PER_MILLION if record["api"] == "decisions" else config.PRICES_PER_MILLION.get(record["model"])
    if prices is None or record["input_tokens"] is None:
        return None
    cached = record["cached_tokens"] or 0
    fresh = max(record["input_tokens"] - cached, 0)
    output = record["output_tokens"] or 0
    return round((fresh * prices["input"] + cached * prices["cached_input"] + output * prices["output"]) / 1_000_000, 6)


def parse_reply(turn: dict, allow_clarification: bool) -> dict:
    """Turn the model's final message into {kind, text, citations}."""
    if turn.get("refusal"):
        return {"kind": "declined", "text": f"The model declined to answer this request: {turn['refusal']}", "citations": []}
    text = (turn.get("text") or "").strip()
    try:
        data = json.loads(text)
        kind = data["kind"]
        if kind not in ("answer", "clarification", "limitation") or (kind == "clarification" and not allow_clarification):
            kind = "answer"
        citations = [
            {"source": str(c["source"]), "section": c.get("section")}
            for c in data.get("citations") or [] if isinstance(c, dict) and c.get("source")
        ]
        return {"kind": kind, "text": str(data["text"]).strip(), "citations": citations}
    except (json.JSONDecodeError, KeyError, TypeError):
        if not text:
            reason = ("the model ran out of output tokens before answering" if turn.get("incomplete")
                      else "the model returned no text")
            raise AuraError("empty_answer", f"No answer was produced: {reason}. Retry, or ask a narrower question.", "answering") from None
        return {"kind": "answer", "text": text, "citations": [], "unstructured": True}
