from dataclasses import dataclass
import hashlib
import json
from time import perf_counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.services.ai_model_service import ModelGatewayResponse, SuggestionModelGateway
from app.services.customer_import_service import IMPORT_FIELDS


IMPORT_FIELD_DESCRIPTIONS = {
    "parent_name": "家长或主要联系人称呼",
    "student_name": "学生或学员称呼",
    "phone": "联系电话",
    "student_grade": "学生就读年级",
    "intent_subject": "意向补习科目",
    "lead_source": "客户线索来源或获客渠道",
    "wechat_id": "微信账号",
    "campus_name": "目标或意向校区",
    "distance_km": "客户到校区的距离",
    "current_school": "学生当前就读学校",
    "current_score_level": "当前成绩或学习水平",
    "current_learning_status": "学习现状、问题或学情描述",
    "has_previous_tutoring": "过去是否有补课经历",
    "is_learning_elsewhere": "当前是否在其他机构学习",
}

SAFE_HEADER_FIELD_MAP = {
    "家长称呼列": "parent_name",
    "学生称呼列": "student_name",
    "联系电话列": "phone",
    "学生年级列": "student_grade",
    "意向科目列": "intent_subject",
    "客户来源列": "lead_source",
    "微信账号列": "wechat_id",
    "目标校区列": "campus_name",
    "到校距离列": "distance_km",
    "当前学校列": "current_school",
    "成绩层级列": "current_score_level",
    "学习现状列": "current_learning_status",
    "补课经历状态列": "has_previous_tutoring",
    "其他机构状态列": "is_learning_elsewhere",
}

LOCALLY_EXCLUDED_SAFE_HEADERS = {
    "历史跟进列",
    "客户分层列",
    "微信状态列",
}

IMPORT_MAPPING_SYSTEM_PROMPT = (
    "你是客户数据迁移的字段分析助手。输入已经在本机完成脱敏，只含列编号、安全描述、"
    "数据形态统计和合成样例。不得猜测或还原任何真实姓名、电话、学校、机构或文件名。"
    "safe_header 是本机根据原表头改写出的通用业务含义，可以作为主要语义证据；"
    "synthetic_examples 只是类型示例，不要因为它是泛称而降低置信度。"
    "当 safe_header 与标准字段含义一致且数据形态不冲突时，可将置信度设为 0.8 以上并标记 uncertain=false。"
    "locally_resolved_columns 和 locally_excluded_columns 已由本机规则确定，不要在 mappings 中重复返回；"
    "mappings 只分析 privacy_package.columns 中仍未确定的列。"
    "请判断每列是否对应允许导入的标准字段。证据不足时 target_field 必须为 null，"
    "uncertain 必须为 true。一个标准字段最多对应一列；历史跟进列和自定义业务列不映射。"
    "同时判断表格是否为一行一个客户；无法确认时返回 unknown。"
    "仅输出 JSON 对象，只允许包含 table_structure、structure_reason、mappings 三个字段。"
)


class ImportMappingCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column_id: str = Field(min_length=1, max_length=30)
    target_field: str | None = Field(default=None, max_length=60)
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1, max_length=300)
    uncertain: bool


class ImportMappingModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table_structure: Literal["one_customer_per_row", "unknown"]
    structure_reason: str = Field(min_length=1, max_length=300)
    mappings: list[ImportMappingCandidate] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_unique_columns(self) -> "ImportMappingModelOutput":
        column_ids = [item.column_id for item in self.mappings]
        if len(column_ids) != len(set(column_ids)):
            raise ValueError("模型返回了重复列。")
        return self


@dataclass(frozen=True)
class CustomerImportAIAnalysis:
    model_attempted: bool
    model_enhanced: bool
    detected_mapping: dict[str, str]
    suggestions: list[dict[str, Any]]
    warnings: list[str]
    table_structure: str
    structure_reason: str
    payload_digest: str
    provider: str | None = None
    model_name: str | None = None
    prompt_version: str = "customer-import-mapping-v1"
    latency_ms: int | None = None
    token_input: int | None = None
    token_output: int | None = None
    fallback_reason: str | None = None


def customer_import_ai_payload_digest(ai_payload: dict[str, Any]) -> str:
    serialized = json.dumps(ai_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _base_suggestions(privacy_report: dict[str, Any]) -> tuple[dict[str, str], list[dict[str, Any]]]:
    local_by_id = {item["column_id"]: item for item in privacy_report["local_columns"]}
    detected_mapping: dict[str, str] = {}
    suggestions: list[dict[str, Any]] = []
    used_targets: set[str] = set()
    for column in privacy_report["ai_payload"]["columns"]:
        local = local_by_id[column["column_id"]]
        detected_field = column.get("detected_field")
        semantic_field = SAFE_HEADER_FIELD_MAP.get(column.get("safe_header"))
        target_field = detected_field or semantic_field
        target_available = target_field in IMPORT_FIELDS and target_field not in used_targets
        if target_available:
            detected_mapping[local["source_header"]] = target_field
            used_targets.add(target_field)
        is_excluded = column.get("safe_header") in LOCALLY_EXCLUDED_SAFE_HEADERS
        is_duplicate = target_field in IMPORT_FIELDS and not target_available
        if detected_field in IMPORT_FIELDS and target_available:
            source = "local_rule"
            reason = "本机规则已识别。"
        elif semantic_field in IMPORT_FIELDS and target_available:
            source = "local_semantic"
            reason = "原表头已在本机改写为明确的通用业务语义。"
        elif is_excluded:
            source = "local_excluded"
            reason = "该列属于历史或辅助信息，不写入客户基础字段。"
        elif is_duplicate:
            source = "unmapped"
            reason = "同一标准字段出现多列，请人工确认。"
        else:
            source = "unmapped"
            reason = "本机规则暂未识别。"
        suggestions.append(
            {
                "column_id": column["column_id"],
                "source_header": local["source_header"],
                "target_field": target_field if target_available else None,
                "confidence": 1.0 if source == "local_rule" else 0.9 if source == "local_semantic" else 0.0,
                "reason": reason,
                "uncertain": source == "unmapped",
                "applied": target_available,
                "source": source,
            }
        )
    return detected_mapping, suggestions


def _fallback_analysis(
    privacy_report: dict[str, Any],
    *,
    gateway: SuggestionModelGateway,
    payload_digest: str,
    attempted: bool,
    reason: str,
    latency_ms: int | None = None,
    token_input: int | None = None,
    token_output: int | None = None,
) -> CustomerImportAIAnalysis:
    detected_mapping, suggestions = _base_suggestions(privacy_report)
    return CustomerImportAIAnalysis(
        model_attempted=attempted,
        model_enhanced=False,
        detected_mapping=detected_mapping,
        suggestions=suggestions,
        warnings=["AI 分析未生效，已保留本机规则识别结果。"],
        table_structure="unknown",
        structure_reason="AI 分析未生效，需通过导入预览人工确认表格结构。",
        payload_digest=payload_digest,
        provider=gateway.provider,
        model_name=gateway.model_name,
        latency_ms=latency_ms,
        token_input=token_input,
        token_output=token_output,
        fallback_reason=reason,
    )


def analyze_customer_import_mapping(
    privacy_report: dict[str, Any],
    *,
    gateway: SuggestionModelGateway,
    timeout_seconds: float,
    blocked_reason: str | None = None,
) -> CustomerImportAIAnalysis:
    ai_payload = privacy_report["ai_payload"]
    payload_digest = customer_import_ai_payload_digest(ai_payload)
    if blocked_reason:
        return _fallback_analysis(
            privacy_report,
            gateway=gateway,
            payload_digest=payload_digest,
            attempted=False,
            reason=blocked_reason,
        )
    if (
        privacy_report.get("raw_values_included")
        or not privacy_report.get("external_send_ready")
        or ai_payload.get("raw_values_included")
        or ai_payload.get("source_file_name_included")
    ):
        return _fallback_analysis(
            privacy_report,
            gateway=gateway,
            payload_digest=payload_digest,
            attempted=False,
            reason="privacy_check_failed",
        )
    if not gateway.enabled:
        return _fallback_analysis(
            privacy_report,
            gateway=gateway,
            payload_digest=payload_digest,
            attempted=False,
            reason="provider_disabled",
        )

    generate_json = getattr(gateway, "generate_json", None)
    if not callable(generate_json):
        return _fallback_analysis(
            privacy_report,
            gateway=gateway,
            payload_digest=payload_digest,
            attempted=False,
            reason="provider_not_supported",
        )

    _, base_suggestions = _base_suggestions(privacy_report)
    source_by_id = {item["column_id"]: item for item in base_suggestions}
    unresolved_columns = [
        column
        for column in ai_payload["columns"]
        if source_by_id[column["column_id"]]["source"] == "unmapped"
    ]
    model_payload = {
        "privacy_package": {
            **{key: value for key, value in ai_payload.items() if key != "columns"},
            "columns": unresolved_columns,
        },
        "locally_resolved_columns": [
            {
                "column_id": item["column_id"],
                "target_field": item["target_field"],
            }
            for item in base_suggestions
            if item["applied"]
        ],
        "locally_excluded_columns": [
            item["column_id"]
            for item in base_suggestions
            if item["source"] == "local_excluded"
        ],
        "allowed_fields": IMPORT_FIELD_DESCRIPTIONS,
        "output_contract": {
            "table_structure": "one_customer_per_row 或 unknown",
            "structure_reason": "仅说明脱敏结构证据",
            "mappings": [
                {
                    "column_id": "C1",
                    "target_field": "允许字段名或 null",
                    "confidence": "0 到 1",
                    "reason": "仅说明脱敏证据",
                    "uncertain": "证据不足时为 true",
                }
            ]
        },
    }
    started_at = perf_counter()
    response: ModelGatewayResponse | None = None
    try:
        response = generate_json(
            system_prompt=IMPORT_MAPPING_SYSTEM_PROMPT,
            payload=model_payload,
            timeout_seconds=timeout_seconds,
            max_tokens=1000,
        )
        output = ImportMappingModelOutput.model_validate(response.output)
    except TimeoutError:
        error_code = "timeout"
    except ValidationError:
        error_code = "invalid_output"
    except NotImplementedError:
        error_code = "provider_not_supported"
    except Exception:
        error_code = "provider_error"
    else:
        detected_mapping, suggestions = _base_suggestions(privacy_report)
        suggestion_by_id = {item["column_id"]: item for item in suggestions}
        local_by_id = {item["column_id"]: item for item in privacy_report["local_columns"]}
        used_targets = set(detected_mapping.values())
        warnings: list[str] = []
        for candidate in output.mappings:
            item = suggestion_by_id.get(candidate.column_id)
            local = local_by_id.get(candidate.column_id)
            if not item or not local:
                warnings.append(f"模型返回了未知列 {candidate.column_id}，已忽略。")
                continue
            target = candidate.target_field
            if target is not None and target not in IMPORT_FIELDS:
                warnings.append(f"{candidate.column_id} 返回了不支持的字段，已忽略。")
                continue
            if item["applied"]:
                if target and target != item["target_field"]:
                    warnings.append(f"{candidate.column_id} 与本机确定结果冲突，已保留本机结果。")
                continue

            item.update(
                target_field=target,
                confidence=candidate.confidence,
                reason=candidate.reason,
                uncertain=candidate.uncertain,
                source="ai",
            )
            if target is None or candidate.uncertain or candidate.confidence < 0.65:
                continue
            if target in used_targets:
                item["reason"] = f"{candidate.reason} 该标准字段已被其他列占用，请人工核对。"
                item["uncertain"] = True
                warnings.append(f"{candidate.column_id} 与其他列争用同一标准字段，未自动采用。")
                continue
            detected_mapping[local["source_header"]] = target
            used_targets.add(target)
            item["applied"] = True

        return CustomerImportAIAnalysis(
            model_attempted=True,
            model_enhanced=True,
            detected_mapping=detected_mapping,
            suggestions=suggestions,
            warnings=warnings,
            table_structure=output.table_structure,
            structure_reason=output.structure_reason,
            payload_digest=payload_digest,
            provider=gateway.provider,
            model_name=gateway.model_name,
            latency_ms=round((perf_counter() - started_at) * 1000),
            token_input=response.token_input,
            token_output=response.token_output,
        )

    return _fallback_analysis(
        privacy_report,
        gateway=gateway,
        payload_digest=payload_digest,
        attempted=True,
        reason=error_code,
        latency_ms=round((perf_counter() - started_at) * 1000),
        token_input=response.token_input if response else None,
        token_output=response.token_output if response else None,
    )
