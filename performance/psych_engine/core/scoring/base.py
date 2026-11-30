from __future__ import annotations

from abc import ABC, abstractmethod

from core.models import Question, ResponseVector, ScoreResult


class BaseScorer(ABC):
    version: str = "base"

    @abstractmethod
    def score(
        self,
        response_vector: ResponseVector,
        questions: list[Question] | None = None,
    ) -> ScoreResult:
        raise NotImplementedError
