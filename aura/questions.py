"""Sample questions, read from their source files. Only the ID and wording are exposed:
categories, rationales and expected answers never reach the page or a prompt."""
from __future__ import annotations

import csv

from . import config


def load_questions() -> list[dict]:
    questions = []
    # The seed file is not quoted and one question contains a comma, so split each line
    # into exactly three fields instead of trusting a CSV parser with the wording.
    for line in config.SEED_QUESTIONS.read_text(encoding="utf-8").splitlines()[1:]:
        if line.strip():
            question_id, _category, wording = line.split(",", 2)
            questions.append({"id": question_id.strip(), "question": wording.strip(), "set": "seed"})
    if config.ADDITIONAL_QUESTIONS.exists():
        with config.ADDITIONAL_QUESTIONS.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                questions.append({"id": row["question_id"], "question": row["question"], "set": "additional"})
    return questions
