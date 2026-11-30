from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

OptionKey = Literal["A", "B", "C", "D"]
VALID_OPTIONS: tuple[OptionKey, ...] = ("A", "B", "C", "D")
ACTION_MODES: tuple[str, ...] = ("FF", "FT", "QS", "IM")


@dataclass(frozen=True)
class Question:
    id: int
    prompt: str
    options: dict[OptionKey, str]
    tags: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.id < 1:
            raise ValueError(f"Question id must be >= 1, got {self.id}")
        if not self.prompt.strip():
            raise ValueError(f"Question {self.id} has an empty prompt.")
        if set(self.options.keys()) != set(VALID_OPTIONS):
            raise ValueError(f"Question {self.id} must define exact option keys {VALID_OPTIONS}")
        for key, text in self.options.items():
            if not text.strip():
                raise ValueError(f"Question {self.id} option '{key}' is empty.")


@dataclass(frozen=True)
class ItemResponse:
    question_id: int
    most: OptionKey
    least: OptionKey
    duration_ms: int | None = None

    def __post_init__(self) -> None:
        if self.most not in VALID_OPTIONS:
            raise ValueError(f"Q{self.question_id}: invalid 'most' option '{self.most}'")
        if self.least not in VALID_OPTIONS:
            raise ValueError(f"Q{self.question_id}: invalid 'least' option '{self.least}'")
        if self.most == self.least:
            raise ValueError(f"Q{self.question_id}: 'most' and 'least' cannot both be '{self.most}'")
        if self.duration_ms is not None and self.duration_ms < 0:
            raise ValueError(f"Q{self.question_id}: duration_ms cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "most": self.most,
            "least": self.least,
            "duration_ms": self.duration_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ItemResponse:
        return cls(
            question_id=int(data["question_id"]),
            most=data["most"],
            least=data["least"],
            duration_ms=data.get("duration_ms"),
        )


@dataclass(frozen=True)
class ResponseVector:
    responses: tuple[ItemResponse, ...]
    expected_count: int = 36

    def __post_init__(self) -> None:
        if not isinstance(self.responses, tuple):
            object.__setattr__(self, "responses", tuple(self.responses))

        ids = [r.question_id for r in self.responses]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate question_id entries found in ResponseVector.")
        if len(ids) != self.expected_count:
            raise ValueError(f"Expected {self.expected_count} responses, got {len(ids)}.")

    def by_question_id(self) -> dict[int, ItemResponse]:
        return {r.question_id: r for r in self.responses}

    def total_duration_ms(self) -> int | None:
        timings = [r.duration_ms for r in self.responses if r.duration_ms is not None]
        return sum(timings) if len(timings) == len(self.responses) else None

    def to_list(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in sorted(self.responses, key=lambda x: x.question_id)]

    @classmethod
    def from_list(cls, items: list[dict[str, Any]], expected_count: int = 36) -> ResponseVector:
        parsed = tuple(ItemResponse.from_dict(item) for item in items)
        return cls(responses=parsed, expected_count=expected_count)


@dataclass(frozen=True)
class ScoreResult:
    scorer_version: str
    ff: int
    ft: int
    qs: int
    im: int
    ergs: dict[str, int]
    strengths: dict[str, str]
    natural_advantage: str
    is_transition: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for mode, val in self.mo_dict.items():
            if not (1 <= val <= 10):
                raise ValueError(f"{mode} score must be between 1 and 10, got {val}")
        if sum(self.ergs.values()) != 100:
            raise ValueError(f"ERGs must sum to 100, got {sum(self.ergs.values())}")

    @property
    def mo_dict(self) -> dict[str, int]:
        return {"FF": self.ff, "FT": self.ft, "QS": self.qs, "IM": self.im}

    @property
    def mo_string(self) -> str:
        return f"{self.ff}-{self.ft}-{self.qs}-{self.im}"


def load_questions(path: str | Path, expected_count: int | None = 36) -> list[Question]:
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8") as f:
        payload = json.load(f)

    raw_questions = payload.get("questions")
    if not isinstance(raw_questions, list):
        raise ValueError("JSON must contain a top-level 'questions' list.")

    questions = [
        Question(
            id=int(q["id"]),
            prompt=str(q["prompt"]),
            options={k: str(v) for k, v in q["options"].items()},
            tags=dict(q.get("tags", {})),
        )
        for q in raw_questions
    ]

    ids = [q.id for q in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate question IDs detected in questions.json.")
    if expected_count is not None and len(questions) != expected_count:
        raise ValueError(f"Expected {expected_count} questions, found {len(questions)} in {file_path}.")

    return sorted(questions, key=lambda q: q.id)
