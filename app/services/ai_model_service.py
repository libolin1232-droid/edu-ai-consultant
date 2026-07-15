from dataclasses import dataclass
from time import perf_counter
from typing import Any, Protocol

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


def configured_model_gateway() -> SuggestionModelGateway:
    provider = settings.ai_model_provider.strip().lower()
    if provider == "disabled":
        return DisabledModelGateway()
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
