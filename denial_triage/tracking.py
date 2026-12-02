"""Token, latency, and cost totals for one crew run."""

from __future__ import annotations

from denial_triage.models import RunMetrics, StepUsage


def estimate_tokens(text: str) -> int:
    """Same rough count the offline model can make without a tokenizer: 4 characters per token."""
    return max(1, (len(text) + 3) // 4)


class RunTracker:
    def __init__(
        self,
        model: str,
        *,
        prompt_usd_per_1k: float = 0.0,
        completion_usd_per_1k: float = 0.0,
    ) -> None:
        self.model = model
        self.prompt_usd_per_1k = prompt_usd_per_1k
        self.completion_usd_per_1k = completion_usd_per_1k
        self.steps: list[StepUsage] = []

    def add(
        self,
        *,
        agent: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: float,
    ) -> None:
        cost = (prompt_tokens / 1000) * self.prompt_usd_per_1k + (
            completion_tokens / 1000
        ) * self.completion_usd_per_1k
        self.steps.append(
            StepUsage(
                agent=agent,
                model=self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=round(latency_ms, 3),
                cost_usd=round(cost, 6),
            )
        )

    def finish(self, wall_clock_ms: float) -> RunMetrics:
        return RunMetrics(
            model=self.model,
            steps=list(self.steps),
            total_prompt_tokens=sum(step.prompt_tokens for step in self.steps),
            total_completion_tokens=sum(step.completion_tokens for step in self.steps),
            total_latency_ms=round(sum(step.latency_ms for step in self.steps), 3),
            wall_clock_ms=round(wall_clock_ms, 3),
            total_cost_usd=round(sum(step.cost_usd for step in self.steps), 6),
        )
