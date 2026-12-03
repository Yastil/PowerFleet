"""Fixed configuration: paths, the routing policy, and published token prices."""
from __future__ import annotations

import os
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "input" / "docs"
DATA_DIR = ROOT / "input" / "data"
SEED_QUESTIONS = ROOT / "input" / "questions_seed.csv"
ADDITIONAL_QUESTIONS = ROOT / "eval" / "questions_additional.csv"

# --- Routing policy (sent to POST /v1/decisions) -------------------------------------
ROUTER_MODEL = "gpt-6-luna"
ROUTER_QUESTION_NAME = "selected_model"
ROUTER_INSTRUCTION = (
    "Choose the least expensive model likely to handle this request accurately. "
    "Consider the work remaining after document retrieval, the available structured "
    "operations, the number of sources that must be combined, and whether the user needs "
    "a lookup, troubleshooting sequence, interpretation, or comparison of competing "
    "explanations. A long question can still be a simple lookup. Missing records and vague "
    "wording can require a limitation or clarification. Choose a model that can communicate "
    "that accurately."
)
# Ordered cheapest to most expensive. The order is also used by the evaluation report.
MODEL_CHOICES: list[dict[str, str]] = [
    {
        "value": "gpt-6-luna",
        "description": (
            "Direct documented answers, straightforward structured queries, and simple "
            "clarifications. Examples include defining a current error code or ranking "
            "assets by one metric."
        ),
    },
    {
        "value": "gpt-6.1-terra",
        "description": (
            "Focused troubleshooting that requires selecting and ordering several documented "
            "checks, such as E104 combined with missing trips on a PX-200."
        ),
    },
    {
        "value": "gpt-6.2-sol",
        "description": (
            "Interpretation that combines computed observations with documentation, such as "
            "explaining an asset’s repeated battery alerts or regional "
            "refrigerated-temperature behavior."
        ),
    },
    {
        "value": "gpt-6.2-astra",
        "description": (
            "Multi-part investigations that require weighing competing explanations or "
            "prioritizing findings across several assets and operational signals."
        ),
    },
]
MODEL_IDS = [choice["value"] for choice in MODEL_CHOICES]

# --- Per-turn budget -----------------------------------------------------------------
MAX_RESPONSES_CALLS = 2  # plus exactly one Decisions call
MAX_CLARIFICATIONS = 5
MAX_OUTPUT_TOKENS = 6000
REQUEST_TIMEOUT_SECONDS = 90.0
MAX_EXCERPTS = 4

# --- Prices in USD per 1M tokens -----------------------------------------------------
# Standard tier, short context, read from developers.openai.com/api/docs/pricing and the
# Decisions guide on 2026-12-03. Used only to estimate cost from measured token counts.
PRICES_PER_MILLION = {
    "gpt-6-luna": {"input": 0.10, "cached_input": 0.01, "output": 0.50},
    "gpt-6.1-terra": {"input": 1.00, "cached_input": 0.05, "output": 5.00},
    "gpt-6.2-sol": {"input": 2.00, "cached_input": 0.10, "output": 10.00},
    "gpt-6.2-astra": {"input": 8.00, "cached_input": 0.40, "output": 40.00},
}
# Decisions API: input tokens only; output tokens are not charged.
DECISIONS_PRICE_PER_MILLION = {"input": 0.10, "cached_input": 0.01, "output": 0.0}


def openai_base_url() -> str | None:
    """Test hook: point the backend at a local mock instead of api.openai.com."""
    return os.environ.get("AURA_OPENAI_BASE_URL") or None


def reference_date() -> date:
    """The date that "today" means when a question uses relative dates.

    Defaults to the current UTC date. AURA_REFERENCE_DATE=YYYY-MM-DD pins it, and the
    evaluation runner always injects a fixed date so results are reproducible.
    """
    pinned = os.environ.get("AURA_REFERENCE_DATE")
    if pinned:
        return date.fromisoformat(pinned)
    return datetime.now(timezone.utc).date()
