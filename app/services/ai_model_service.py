from dataclasses import dataclass
import json
from time import perf_counter
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.config import settings


class ModelSuggestionInput(BaseModel):
    primary_objection: str
    followup_summary: str
    customer_context: dict[str, str]
    rule_suggestion: dict[str, str | None]
    referenced_knowledge: list[dict[str, Any]] = Field(default_factory=list)
    guardrails: list[str] = Field(default_factory=list)


class ModelSuggestionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_direction: str | None = Field(default=None, max_length=1200)
    recommended_script: str | None = Field(default=None, max_length=2000)
    confidence_feedback: str | None = Field(default=None, max_length=800)

    @model_validator(mode="after")
    def require_useful_advice(self) -> "ModelSuggestionOutput":
        if not any(
            [self.strategy_direction, self.recommended_script, self.confidence_feedback]
        ):
            raise ValueError("模型没有返回可用建议。")
        return self


@dataclass(frozen=True)
class ModelGatewayResponse:
    output: dict[str, Any]
    token_input: int | None = None
    token_output: int | None = None


class SuggestionModelGateway(Protocol):
    enabled: bool
    provider: str | None
    model_name: str | None

    def generate(
        self,
        payload: ModelSuggestionInput,
        timeout_seconds: float,
    ) -> ModelGatewayResponse: ...


@dataclass(frozen=True)
class ModelEnhancementResult:
    attempted: bool
    output: ModelSuggestionOutput | None = None
    provider: str | None = None
    model_name: str | None = None
    prompt_version: str | None = None
    latency_ms: int | None = None
    token_input: int | None = None
    token_output: int | None = None
    error_code: str | None = None


class DisabledModelGateway:
    enabled = False
    provider = None
    model_name = None

    def generate(
        self,
        payload: ModelSuggestionInput,
        timeout_seconds: float,
    ) -> ModelGatewayResponse:
        raise RuntimeError("Disabled model gateway must not be called.")


class UnavailableConfiguredGateway:
    enabled = True

    def __init__(self, provider: str, model_name: str | None) -> None:
        self.provider = provider
        self.model_name = model_name

    def generate(
        self,
        payload: ModelSuggestionInput,
        timeout_seconds: float,
    ) -> ModelGatewayResponse:
        raise NotImplementedError("Configured model provider is not installed.")


class MoonshotModelGateway:
    enabled = True
    provider = "moonshot"

    def __init__(
        self,
        *,
        api_key: str | None,
        model_name: str | None,
        base_url: str,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")
        self.client = client

    def generate(
        self,
        payload: ModelSuggestionInput,
        timeout_seconds: float,
    ) -> ModelGatewayResponse:
        return self.generate_json(
            system_prompt=(
                "你是 K12 教培咨询师的跟进建议助手。只依据用户提供的脱敏资料回答，"
                "不得编造客户事实、课程类型、效果承诺或优惠政策；不得修改客户阶段、"
                "任务、邀约或成交结果。仅输出 JSON 对象，且只允许包含 "
                "strategy_direction、recommended_script、confidence_feedback 三个字段。"
            ),
            payload=payload.model_dump(mode="json"),
            timeout_seconds=timeout_seconds,
            max_tokens=1200,
        )

    def generate_json(
        self,
        *,
        system_prompt: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 1200,
    ) -> ModelGatewayResponse:
        if not self.api_key or not self.model_name:
            raise RuntimeError("Moonshot model configuration is incomplete.")

        request_body: dict[str, Any] = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(payload, ensure_ascii=False),
                },
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": max_tokens,
        }
        if self.model_name.startswith(("kimi-k2.5", "kimi-k2.6")):
            request_body["thinking"] = {"type": "disabled"}

        try:
            if self.client is not None:
                response = self.client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=request_body,
                    timeout=timeout_seconds,
                )
            else:
                with httpx.Client(timeout=timeout_seconds) as client:
                    response = client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._headers(),
                        json=request_body,
                    )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise TimeoutError from exc

        response_body = response.json()
        choices = response_body.get("choices") or []
        if not choices:
            raise ValueError("Moonshot response does not contain choices.")
        content = choices[0].get("message", {}).get("content")
        if not isinstance(content, str):
            raise ValueError("Moonshot response does not contain text content.")

        usage = response_body.get("usage") or {}
        return ModelGatewayResponse(
            output=json.loads(content),
            token_input=usage.get("prompt_tokens"),
            token_output=usage.get("completion_tokens"),
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }


def configured_model_gateway() -> SuggestionModelGateway:
    provider = settings.ai_model_provider.strip().lower()
    if provider == "disabled":
        return DisabledModelGateway()
    if provider in {"moonshot", "kimi"}:
        return MoonshotModelGateway(
            api_key=settings.moonshot_api_key,
            model_name=settings.ai_model_name,
            base_url=settings.moonshot_api_base_url,
        )
    return UnavailableConfiguredGateway(provider=provider, model_name=settings.ai_model_name)


def request_model_enhancement(
    gateway: SuggestionModelGateway,
    payload: ModelSuggestionInput,
    timeout_seconds: float,
    prompt_version: str,
) -> ModelEnhancementResult:
    if not gateway.enabled:
        return ModelEnhancementResult(attempted=False)

    started_at = perf_counter()
    try:
        response = gateway.generate(payload=payload, timeout_seconds=timeout_seconds)
        output = ModelSuggestionOutput.model_validate(response.output)
    except TimeoutError:
        error_code = "timeout"
    except ValidationError:
        error_code = "invalid_output"
    except NotImplementedError:
        error_code = "provider_not_installed"
    except Exception:
        error_code = "provider_error"
    else:
        return ModelEnhancementResult(
            attempted=True,
            output=output,
            provider=gateway.provider,
            model_name=gateway.model_name,
            prompt_version=prompt_version,
            latency_ms=round((perf_counter() - started_at) * 1000),
            token_input=response.token_input,
            token_output=response.token_output,
        )

    return ModelEnhancementResult(
        attempted=True,
        provider=gateway.provider,
        model_name=gateway.model_name,
        prompt_version=prompt_version,
        latency_ms=round((perf_counter() - started_at) * 1000),
        error_code=error_code,
    )


def merge_model_enhancement(
    rule_result: dict[str, Any],
    enhancement: ModelEnhancementResult,
) -> dict[str, Any]:
    merged = dict(rule_result)
    merged["model_enhanced"] = enhancement.output is not None
    if enhancement.output:
        editable_fields = (
            "strategy_direction",
            "recommended_script",
            "confidence_feedback",
        )
        merged["rule_fallback"] = {
            field: rule_result.get(field)
            for field in editable_fields
        }
        for field, value in enhancement.output.model_dump(exclude_none=True).items():
            merged[field] = value
    elif enhancement.attempted:
        merged["model_fallback_reason"] = enhancement.error_code
    return merged
