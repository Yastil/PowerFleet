"""The LangGraph workflow. The browser and the evaluation runner both call Aura.ask().

    begin_turn -> retrieve (BM25) -> route (Decisions API) -> draft (Responses call 1)
        -> finish                              when the model answered or asked to clarify
        -> run_tools -> render -> finish       when the rows are a plain ranking or list
                     -> explain (Responses call 2) -> finish   when the rows need explaining

Budget per turn: one Decisions call and at most two Responses calls.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from . import config, prompts
from .database import ALERTS_CSV, METRICS_CSV, REGISTRY_CSV, load_database
from .docs_index import DocsIndex
from .llm import AuraError, OpenAIGateway, parse_reply
from .tools import Toolbox, can_render_directly, render_rows

log = logging.getLogger("aura")
MAX_OPERATIONS_PER_TURN = 8


class TurnState(TypedDict, total=False):
    # Conversation: kept across turns by the checkpointer.
    question: str  # the original question, never rewritten
    clarifications: list[dict]  # [{"question": Aura's question, "reply": the user's reply or None}]
    # This turn only: reset on every call.
    reply: str | None
    reference_date: str
    forced_model: str | None  # evaluation baselines only; skips the router
    excerpts: list[dict]
    route: dict | None
    first_input: list[dict]
    model_items: list[dict]
    pending_calls: list[dict]
    operations: list[dict]
    answer: dict | None
    rendered_directly: bool
    usage: list[dict]
    error: dict | None


@dataclass
class TurnContext:
    """Per-request objects that must never be persisted. LangGraph keeps the runtime
    context out of state and checkpoints, which is why the API key travels here."""

    gateway: OpenAIGateway


class Aura:
    def __init__(self, docs_dir=config.DOCS_DIR, data_dir=config.DATA_DIR):
        self.docs = DocsIndex.from_dir(docs_dir)
        self.db = load_database(data_dir)
        self.toolbox = Toolbox(self.db, self.docs)
        self.csv_sources = {REGISTRY_CSV, METRICS_CSV, ALERTS_CSV}
        self.checkpointer = InMemorySaver()
        self.graph = self._build()

    def _build(self):
        graph = StateGraph(TurnState, context_schema=TurnContext)
        for name in ("begin_turn", "retrieve", "route", "draft", "run_tools", "render", "explain", "finish"):
            graph.add_node(name, getattr(self, f"_{name}"))
        graph.add_edge(START, "begin_turn")
        graph.add_edge("begin_turn", "retrieve")
        graph.add_edge("retrieve", "route")
        graph.add_conditional_edges("route", lambda s: "finish" if s.get("error") or s.get("answer") else "draft", ["finish", "draft"])
        graph.add_conditional_edges("draft", self._after_draft, ["finish", "run_tools"])
        graph.add_conditional_edges("run_tools", self._after_tools, ["render", "explain"])
        graph.add_edge("render", "finish")
        graph.add_edge("explain", "finish")
        graph.add_edge("finish", END)
        return graph.compile(checkpointer=self.checkpointer)

    # --- public entry point ------------------------------------------------------------
    def ask(self, *, api_key: str, question: str | None = None, reply: str | None = None,
            conversation_id: str | None = None, reference_date: str | None = None,
            forced_model: str | None = None) -> dict:
        """Run one turn. Pass `question` to start, or `conversation_id` + `reply` to answer
        a clarifying question. Returns a result dict; failures come back under "error"."""
        started = time.perf_counter()
        turn: dict = {
            "reply": None, "reference_date": reference_date or config.reference_date().isoformat(),
            "forced_model": forced_model, "excerpts": [], "route": None, "first_input": [], "model_items": [],
            "pending_calls": [], "operations": [], "answer": None, "rendered_directly": False, "usage": [], "error": None,
        }
        try:
            if not (api_key or "").strip():
                raise AuraError("missing_api_key", "Enter an OpenAI API key in the API Key field at the bottom of the page, then retry.", "request", 401)
            if forced_model and forced_model not in config.MODEL_IDS:
                raise AuraError("invalid_model", f"'{forced_model}' is not one of the four configured models.", "request", 400)
            if reply is not None:
                thread = {"configurable": {"thread_id": conversation_id or ""}}
                saved = self.graph.get_state(thread).values if conversation_id else {}
                pending = saved.get("clarifications") or []
                if not pending or not reply.strip():
                    raise AuraError("no_pending_clarification",
                                    "There is no open clarifying question to reply to. Submit the question again.", "request", 409)
                turn["reply"] = reply.strip()
            else:
                if not (question or "").strip():
                    raise AuraError("empty_question", "Type a question first.", "request", 400)
                conversation_id = uuid.uuid4().hex
                thread = {"configurable": {"thread_id": conversation_id}}
                turn.update(question=question.strip(), clarifications=[])
            state = self.graph.invoke(turn, thread, context=TurnContext(gateway=OpenAIGateway(api_key.strip())))
        except AuraError as error:
            state = {"question": question or "", "error": error.as_dict()}

        result = self._present(state, conversation_id, started)
        if not result.get("error") and result["kind"] != "clarification" and conversation_id:
            self.checkpointer.delete_thread(conversation_id)  # the conversation is over
        log.info("turn conversation=%s outcome=%s model=%s operations=%s api_calls=%s latency_ms=%s",
                 conversation_id, result.get("error", {}).get("code") or result.get("kind"),
                 (result.get("route") or {}).get("selected_model"),
                 [op["name"] for op in result.get("evidence", {}).get("operations", [])],
                 result["usage"]["api_calls"]["total"], result["latency_ms"])
        return result

    # --- nodes -------------------------------------------------------------------------
    def _begin_turn(self, state: TurnState) -> dict:
        """Attach a clarification reply to the question it answers. Re-sending the same
        reply after a failed turn overwrites it, so retries are safe."""
        if not state.get("reply"):
            return {}
        clarifications = [dict(c) for c in state["clarifications"]]
        clarifications[-1]["reply"] = state["reply"]
        return {"clarifications": clarifications}

    def _retrieve(self, state: TurnState) -> dict:
        replies = [c["reply"] for c in state["clarifications"] if c.get("reply")]
        query = " ".join([state["question"], *replies])
        return {"excerpts": self.docs.search(query, limit=config.MAX_EXCERPTS)}

    def _evidence(self, state: TurnState) -> str:
        return prompts.evidence_block(state["question"], state["clarifications"], state["reference_date"],
                                      state["excerpts"], self.db.metadata)

    def _route(self, state: TurnState, runtime: Runtime[TurnContext]) -> dict:
        if state.get("forced_model"):
            return {"route": {"selected_model": state["forced_model"], "forced": True}}
        try:
            decision = runtime.context.gateway.choose_model(self._evidence(state))
        except AuraError as error:
            return {"error": error.as_dict()}
        usage = decision.pop("usage")
        update = {"route": decision, "usage": state["usage"] + [usage]}
        if decision.get("refused"):  # no model was chosen, so none is called
            update["answer"] = {"kind": "declined", "text": prompts.ROUTER_DECLINED, "citations": []}
        return update

    def _asked(self, state: TurnState) -> int:
        return len(state["clarifications"])

    def _call_model(self, state: TurnState, runtime: Runtime[TurnContext], input_items: list, allow_tools: bool) -> dict:
        asked = self._asked(state)
        allow_clarification = asked < config.MAX_CLARIFICATIONS
        return runtime.context.gateway.respond(
            model=state["route"]["selected_model"],
            instructions=prompts.instructions(state["reference_date"], asked),
            input_items=input_items,
            tools=self.toolbox.specs,
            reply_format=prompts.reply_schema(allow_clarification),
            allow_tools=allow_tools,
        )

    def _draft(self, state: TurnState, runtime: Runtime[TurnContext]) -> dict:
        first_input = [{"role": "user", "content": self._evidence(state)}]
        try:
            turn = self._call_model(state, runtime, first_input, allow_tools=True)
            update = {"usage": state["usage"] + [turn["usage"]], "first_input": first_input}
            if turn["function_calls"]:
                return {**update, "pending_calls": turn["function_calls"], "model_items": turn["output_items"]}
            return {**update, "answer": parse_reply(turn, self._asked(state) < config.MAX_CLARIFICATIONS)}
        except AuraError as error:
            return {"error": error.as_dict()}

    @staticmethod
    def _after_draft(state: TurnState) -> str:
        return "run_tools" if state.get("pending_calls") and not state.get("error") else "finish"

    @staticmethod
    def _user_text(state: TurnState) -> str:
        """Everything the user typed in this conversation: the question and any replies."""
        return " ".join([state["question"], *(c["reply"] for c in state["clarifications"] if c.get("reply"))])

    def _run_tools(self, state: TurnState) -> dict:
        seen = {(e["source"], e["heading"]) for e in state["excerpts"]}
        user_text = self._user_text(state)
        operations, searched = [], False
        for index, call in enumerate(state["pending_calls"]):
            if index >= MAX_OPERATIONS_PER_TURN:
                result = {"tool": call["name"], "error": f"Not run: at most {MAX_OPERATIONS_PER_TURN} operations per turn."}
            elif call["name"] == "search_docs" and searched:
                result = {"tool": "search_docs", "error": "Not run: one additional documentation search per turn."}
            else:
                result = self.toolbox.execute(call["name"], call["arguments"], seen, user_text)
                searched = searched or call["name"] == "search_docs"
            try:
                arguments = json.loads(call["arguments"])
            except (json.JSONDecodeError, TypeError):
                arguments = {"unparsed": str(call["arguments"])[:200]}
            operations.append({"call_id": call["call_id"], "name": call["name"], "arguments": arguments, "result": result})
        return {"operations": operations}

    def _after_tools(self, state: TurnState) -> str:
        user_text = self._user_text(state)
        direct = can_render_directly([op["result"] for op in state["operations"]], user_text, self.toolbox.names_asset(user_text))
        return "render" if direct else "explain"

    def _render(self, state: TurnState) -> dict:
        results = [op["result"] for op in state["operations"]]
        text, citations = render_rows(results)
        kind = "answer" if any(r["rows"] for r in results) or not any(r["gaps"] for r in results) else "limitation"
        return {"answer": {"kind": kind, "text": text, "citations": citations}, "rendered_directly": True}

    def _explain(self, state: TurnState, runtime: Runtime[TurnContext]) -> dict:
        outputs = [
            {"type": "function_call_output", "call_id": op["call_id"],
             "output": json.dumps(op["result"], ensure_ascii=False, separators=(",", ":"))}
            for op in state["operations"]
        ]
        # One documentation search per turn beyond the first: the model's own, or else Aura's
        # for the codes and alert types that the rows turned out to contain.
        related: list[dict] = []
        if not any(op["name"] == "search_docs" for op in state["operations"]):
            seen = {(e["source"], e["heading"]) for e in state["excerpts"]}
            related = self.toolbox.related_sections([op["result"] for op in state["operations"]], seen)
            related = [{**item, "rank": len(state["excerpts"]) + n} for n, item in enumerate(related, start=1)]
        extra = [{"role": "user", "content": prompts.related_block(related)}] if related else []
        input_items = [*state["first_input"], *state["model_items"], *outputs, *extra,
                       {"role": "developer", "content": prompts.FINAL_CALL_NOTE}]
        try:
            turn = self._call_model(state, runtime, input_items, allow_tools=False)
            return {"usage": state["usage"] + [turn["usage"]], "excerpts": state["excerpts"] + related,
                    "answer": parse_reply(turn, self._asked(state) < config.MAX_CLARIFICATIONS)}
        except AuraError as error:
            return {"error": error.as_dict()}

    def _finish(self, state: TurnState) -> dict:
        """Check citations against what was actually supplied, and record a clarifying question."""
        answer = state.get("answer")
        if state.get("error") or not answer:
            return {}
        answer = {**answer, "citations": self._checked_citations(state, answer["citations"])}
        update: dict = {"answer": answer}
        if answer["kind"] == "clarification":
            update["clarifications"] = state["clarifications"] + [{"question": answer["text"], "reply": None}]
        return update

    def _checked_citations(self, state: TurnState, cited: list[dict]) -> list[dict]:
        """Keep only citations to sections or files that were really in front of the model,
        and add the CSV files behind any executed operation."""
        supplied = {(e["source"], e["heading"].lower()) for e in state["excerpts"]}
        used_csv: list[str] = []
        for op in state["operations"]:
            result = op["result"]
            if "error" in result:
                continue
            if result["tool"] == "search_docs":
                supplied |= {(row["source"], row["heading"].lower()) for row in result["rows"]}
            else:
                used_csv += [s for s in result["sources"] if s not in used_csv]
        checked: list[dict] = []
        for citation in cited:
            source, section = citation["source"], citation.get("section")
            if source in self.csv_sources and source in used_csv:
                entry = {"source": source, "section": None}
            elif section and (source, section.lower()) in supplied:
                entry = {"source": source, "section": section}
            else:
                continue  # not something the model was given: drop it
            if entry not in checked:
                checked.append(entry)
        for source in used_csv:
            if {"source": source, "section": None} not in checked:
                checked.append({"source": source, "section": None})
        return checked

    # --- result shaping ----------------------------------------------------------------
    def _present(self, state: dict, conversation_id: str | None, started: float) -> dict:
        calls = state.get("usage") or []
        costs = [c["estimated_cost_usd"] for c in calls]
        clarifications = state.get("clarifications") or []
        result = {
            "conversation_id": conversation_id,
            "question": state.get("question", ""),
            "conversation": [c for c in clarifications if c.get("reply")],
            "reference_date": state.get("reference_date"),
            "route": state.get("route"),
            "evidence": {
                "excerpts": state.get("excerpts") or [],
                "operations": [{k: op[k] for k in ("name", "arguments", "result")} for op in state.get("operations") or []],
            },
            "rendered_directly": bool(state.get("rendered_directly")),
            "usage": {
                "api_calls": {
                    "decisions": sum(c["api"] == "decisions" for c in calls),
                    "responses": sum(c["api"] == "responses" for c in calls),
                    "total": len(calls),
                },
                "input_tokens": sum(c["input_tokens"] or 0 for c in calls),
                "output_tokens": sum(c["output_tokens"] or 0 for c in calls),
                "estimated_cost_usd": None if any(c is None for c in costs) else round(sum(costs), 6),
                "calls": calls,
            },
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }
        if state.get("error"):
            result["error"] = state["error"]
            return result
        answer = state["answer"]
        asked = len(clarifications)
        result.update(kind=answer["kind"], text=answer["text"], citations=answer["citations"],
                      clarifications_asked=asked, clarifications_remaining=max(config.MAX_CLARIFICATIONS - asked, 0))
        return result
