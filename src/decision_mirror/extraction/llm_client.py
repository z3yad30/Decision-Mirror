from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol



@dataclass(frozen=True)
class Completion:
    content: str
    finish_reason: str | None
    usage: dict[str, Any] | None
    reasoning_text: str | None = None
    # Which provider and model answered, for the extraction result's record.
    provider: str | None = None
    model: str | None = None


class LLMClient(Protocol):
    def complete(
        self, prompt: str, request: dict[str, Any]
    ) -> Completion: ...


class GatewayExtractionClient:
    """The extraction client: one JSON request in, one JSON reply out.

    Every call goes through ``common.gateway``, which chooses the provider and
    fails over. The reply keeps the provider and model that answered, so an
    extraction result records what produced it.
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_completion_tokens: int = 4096,
        reasoning_effort: str | None = None,
        response_format: dict[str, str] | None = None,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.max_completion_tokens = max_completion_tokens
        self.reasoning_effort = reasoning_effort
        self.response_format = response_format or {"type": "json_object"}
        self.last_provider: str | None = None
        self.last_model: str | None = None

    def complete(self, prompt: str, request: dict[str, Any]) -> Completion:
        from decision_mirror.common.gateway import gateway

        reply = gateway().chat(
            [
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": json.dumps(request, ensure_ascii=False),
                },
            ],
            role="extraction",
            temperature=self.temperature,
            max_tokens=self.max_completion_tokens,
            json_mode=True,
            reasoning_effort=self.reasoning_effort or None,
        )
        self.last_provider = reply.provider
        self.last_model = reply.model
        return Completion(
            content=reply.text,
            finish_reason=reply.finish_reason,
            usage=reply.usage,
            reasoning_text=None,
            provider=reply.provider,
            model=reply.model,
        )


# The old name, kept so the scripts and tests that use it keep working. It no
# longer reaches a provider directly: every call goes through the gateway.
GroqClient = GatewayExtractionClient


class MockClient:
    def __init__(self, mode: str = "valid") -> None:
        if mode not in {"valid", "malformed", "rate_limit", "server_error"}:
            raise ValueError(f"unsupported mock mode: {mode}")
        self.mode = mode
        self.captured_requests: list[dict[str, Any]] = []

    def complete(
        self, prompt: str, request: dict[str, Any]
    ) -> Completion:
        del prompt
        self.captured_requests.append(request)

        if self.mode == "rate_limit":
            from decision_mirror.common.gateway import ProviderError

            raise ProviderError(
                "mock", "simulated rate limit", status=429, retry_after=0.0
            )
        if self.mode == "server_error":
            from decision_mirror.common.gateway import ProviderError

            raise ProviderError("mock", "simulated server error", status=500)
        if self.mode == "malformed":
            return Completion(
                content="not valid JSON",
                finish_reason="stop",
                usage={"total_tokens": 0},
            )

        traits = []
        for index in range(1, 7):
            trait_id = f"T{index:02d}"
            if index == 1:
                traits.append(
                    {
                        "trait_id": trait_id,
                        "trait_name": "Risk Tolerance",
                        "score": 0.5,
                        "confidence": 0.5,
                        "evidence": [request["decision_text"]],
                        "situational_factor": None,
                        "context_notes": "The decision text supports a score.",
                    }
                )
            else:
                names = {
                    2: "Time Horizon",
                    3: "Locus of Priority",
                    4: "Decisiveness Speed",
                    5: "Emotional vs. Analytical Weighting",
                    6: "Self-Consistency",
                }
                traits.append(
                    {
                        "trait_id": trait_id,
                        "trait_name": names[index],
                        "score": None,
                        "confidence": 0.0,
                        "evidence": [],
                        "situational_factor": None,
                        "context_notes": "Insufficient evidence in this item.",
                    }
                )
        content = json.dumps(
            {
                "decision_id": request["decision_id"],
                "extraction_status": "success",
                "traits": traits,
            },
            ensure_ascii=False,
        )
        return Completion(
            content=content,
            finish_reason="stop",
            usage={"total_tokens": 0},
        )
