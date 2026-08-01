from datetime import datetime, timezone
import re
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ai_suggestion import AISuggestion, AISuggestionStatus, AISuggestionType
from app.models.customer import Customer
from app.models.followup import CustomerFollowup, PrimaryObjection
from app.models.knowledge import KnowledgeItem
from app.services.ai_model_service import (
    ModelEnhancementResult,
    ModelSuggestionInput,
    SuggestionModelGateway,
    configured_model_gateway,
    merge_model_enhancement,
    request_model_enhancement,
)
from app.services.ai_usage_guard_service import evaluate_ai_usage_guard
from app.services.knowledge_service import COURSE_TYPE_TERMS, recommend_knowledge_items


PHONE_PATTERN = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
ID_CARD_PATTERN = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
WECHAT_PATTERN = re.compile(
    r"(?i)(?:微信(?:号|ID)?|wx)\s*[:：]?\s*[A-Za-z][-_A-Za-z0-9]{5,19}"
)
PERSON_TITLE_PATTERN = re.compile(
    r"(?<![\u4e00-\u9fff])[\u4e00-\u9fff]{1,4}(?:先生|女士|老师|同学)"
)
COURSE_TYPE_LABELS = {
    "group_class": "班课",
    "one_to_one": "一对一",
    "undecided": "待评估班型",
}


def _redact_free_text(value: str, sensitive_values: tuple[str, ...] = ()) -> str:
    redacted = value
    for sensitive_value in sensitive_values:
        if sensitive_value:
            redacted = redacted.replace(sensitive_value, "[学校已隐藏]")
    redacted = PHONE_PATTERN.sub("[手机号已隐藏]", redacted)
    redacted = EMAIL_PATTERN.sub("[邮箱已隐藏]", redacted)
    redacted = ID_CARD_PATTERN.sub("[身份证号已隐藏]", redacted)
    redacted = WECHAT_PATTERN.sub("微信号[已隐藏]", redacted)
    return PERSON_TITLE_PATTERN.sub("[姓名已隐藏]", redacted)


def _redact_model_value(value: Any, sensitive_values: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        return _redact_free_text(value, sensitive_values)
    if isinstance(value, list):
        return [_redact_model_value(item, sensitive_values) for item in value]
    if isinstance(value, dict):
        return {
            key: _redact_model_value(item, sensitive_values)
            for key, item in value.items()
        }
    return value


def _customer_context(db: Session, followup: CustomerFollowup) -> dict[str, str]:
    customer = db.get(Customer, followup.customer_id)
    if not customer:
        return {
            "grade": "当前年级",
            "subject": "目标科目",
            "school": "在读学校",
            "score_level": "当前成绩层级",
            "course_type": "课程类型未确认",
            "course_type_code": "",
        }

    return {
        "grade": customer.student_grade,
        "subject": customer.intent_subject,
        "school": customer.current_school or "在读学校未填写",
        "score_level": customer.current_score_level or "成绩层级未填写",
        "course_type": COURSE_TYPE_LABELS.get(customer.target_course_type, "课程类型未确认"),
        "course_type_code": customer.target_course_type or "",
    }


def _strategy_by_objection(
    objection: PrimaryObjection,
    context: dict[str, str],
) -> dict[str, str | None]:
    grade = context["grade"]
    subject = context["subject"]
    school = context["school"]
    score_level = context["score_level"]

    rules: dict[PrimaryObjection, dict[str, str | None]] = {
        PrimaryObjection.PRICE_HIGH: {
            "conflict_warning": "家长关注价格时，先不要急着降价或解释优惠，先确认家长是否认可问题诊断和提分路径。",
            "strategy_direction": "先重塑课程价值，再拆解预算顾虑，最后锁定一次低风险测评或试听。",
            "recommended_script": f"我理解您会关注费用。我们先不急着谈报课，先把孩子{grade}{subject}到底卡在哪里判断清楚。如果问题只是刷题量不够，方案会轻一些；如果是方法和知识结构断层，盲目省钱反而会耽误时间。您可以先带孩子来做一次测评，我们把问题讲清楚后再决定值不值得投入。",
            "confidence_feedback": "遇到价格抗拒时，稳住节奏最重要。你不是在卖便宜课，而是在帮家长判断钱该不该花。",
            "knowledge_tip": f"补充{grade}{subject}常见断层点，让家长先看到专业诊断价值。",
        },
        PrimaryObjection.STUDYING_ELSEWHERE: {
            "conflict_warning": "家长已经在别家学习，直接否定竞品容易引发防御，建议用对比诊断切入。",
            "strategy_direction": "承认现有学习安排，再争取一次差异化测评或试听对比。",
            "recommended_script": f"孩子已经在学习是好事，说明家长很重视。我们不需要先判断哪家好坏，可以先看孩子在{school}当前进度下，{grade}{subject}有没有没被解决的具体问题。如果测评后发现现有安排已经足够，我们也会直接告诉您；如果发现有缺口，再考虑是否补充。",
            "confidence_feedback": "这个场景不要硬抢客户，用专业诊断争取比较机会，你会显得更可信。",
            "knowledge_tip": "准备一套“现有补习效果评估问题清单”，帮助家长意识到是否真的有效。",
        },
        PrimaryObjection.DISTANCE_FAR: {
            "conflict_warning": "距离抗拒背后常常是家长觉得不值得跑一趟，核心不是路程，而是到访价值不足。",
            "strategy_direction": "把路程成本转化为一次高价值诊断，先争取明确时间点。",
            "recommended_script": f"确实距离要考虑，所以更不能让您白跑。我们这次到访重点不是简单介绍课程，而是把孩子{grade}{subject}的问题点、适合班型和后续路径一次讲清楚。您可以把它当成一次学习诊断，如果没有价值，我们也不建议您来回折腾。",
            "confidence_feedback": "距离远时别急着弱化距离，要把到访这件事讲得足够值得。",
            "knowledge_tip": "突出测评、班型匹配、阶段规划这三件只有到访才更容易讲清的价值。",
        },
        PrimaryObjection.NEED_CONSIDERATION: {
            "conflict_warning": "“考虑一下”通常不是最终原因，必须追问具体卡点，否则客户容易进入长期沉默。",
            "strategy_direction": "把模糊考虑拆成具体原因，并锁定下一次沟通时间。",
            "recommended_script": "您考虑一下完全正常，我想确认一下，您现在主要是在考虑费用、时间、距离，还是还不确定我们是否真的适合孩子？我好根据您最担心的点，把信息补充清楚。我们也先约一个明确的时间，我到时候只围绕这个问题跟您沟通，不打扰您太久。",
            "confidence_feedback": "你已经拿到继续沟通的口子了，下一步要把模糊抗拒问具体。",
            "knowledge_tip": "把“考虑一下”拆成价格、信任、时间、距离、孩子意愿五类。",
        },
        PrimaryObjection.CONSULTANT_NOT_TRUSTED: {
            "conflict_warning": "专业信任不足时，不要急着推班型，先用年级特点和学科方法建立判断力。",
            "strategy_direction": "先讲清孩子当前阶段的学习压力和学科重难点，再推进测评。",
            "recommended_script": f"{grade}阶段的{subject}不能只看今天会不会做题，更要看方法和知识结构有没有跟上。很多孩子表面是粗心，实际是模型、步骤和审题习惯没建立。我们可以先通过测评看孩子属于哪一种，再决定是否需要系统补。",
            "confidence_feedback": "这个点是你的主场。只要你把阶段特点讲具体，家长会明显更愿意听你继续说。",
            "knowledge_tip": f"准备{grade}{subject}的关键重难点、常见掉队原因和提分路径。",
        },
        PrimaryObjection.PROGRESS_MISMATCH_NEED_CUSTOM_CLASS: {
            "conflict_warning": "进度不匹配时，不能硬塞标准班，否则后续退费和体验风险都会变高。",
            "strategy_direction": "先确认学习断点，再给出定制班型或组班评估路径。",
            "recommended_script": f"如果孩子当前进度和常规班不完全匹配，我们不会硬让孩子跟班。更稳妥的方式是先测出{grade}{subject}断点，再判断是适合插班、短期补差，还是需要单独组班。这样家长投入更可控，孩子也不会一上来就跟不上。",
            "confidence_feedback": "你抓到了交付风险，这其实很专业。不要怕说不适合标准班，家长反而会更信任你。",
            "knowledge_tip": "准备班型匹配口径：插班、短补、组班、个性化四种路径。",
        },
        PrimaryObjection.SCHEDULE_CONFLICT: {
            "conflict_warning": "时间冲突不等于没有需求，关键是找到真实可用时间并锁定日历。",
            "strategy_direction": "先确认家庭固定不可用时间，再给出两个明确备选时段。",
            "recommended_script": "时间确实要匹配好，不然孩子也坚持不下来。我们先不泛泛约时间，我给您两个选择：一个是工作日晚间，一个是周末上午。您选一个最不容易变动的时间，我先帮您预留，到时候如果确实不合适再调整。",
            "confidence_feedback": "时间问题要用选项推进，不要开放式地问“您什么时候有空”。",
            "knowledge_tip": "用二选一邀约法，降低家长决策成本。",
        },
        PrimaryObjection.CHILD_UNWILLING: {
            "conflict_warning": "孩子不愿意时，强推家长决策容易导致爽约或试听效果差。",
            "strategy_direction": "先降低孩子心理压力，把到访包装成体验和诊断，而不是马上补课。",
            "recommended_script": "孩子不愿意很正常，很多孩子一听补课就有压力。我们可以先不跟孩子说一定要报班，只说来做一次学习情况了解，看看哪些地方其实能更轻松。让孩子先感受到不是被批评，而是有人帮他找到方法。",
            "confidence_feedback": "这个场景要照顾孩子感受，你越不强推，家长越容易配合你做第一步。",
            "knowledge_tip": "准备低压力邀约话术，把“补课”换成“测评、体验、找方法”。",
        },
    }

    return rules.get(
        objection,
        {
            "conflict_warning": None,
            "strategy_direction": "先补齐客户信息，确认真实抗拒点，再推进下一步。",
            "recommended_script": f"我想先把孩子{grade}{subject}目前的情况了解清楚，再判断我们能不能帮上忙。这样对您和孩子都更负责。",
            "confidence_feedback": "信息还不够时，不急着成交，先把关键问题问完整。",
            "knowledge_tip": f"补充{grade}{subject}基础学习路径和当前成绩层级：{score_level}。",
        },
    )


def _knowledge_summary(items: list[KnowledgeItem]) -> str | None:
    if not items:
        return None
    points = []
    for item in items[:3]:
        detail = item.talking_points or item.strategy or item.content or item.script
        if detail:
            points.append(f"{item.title}：{detail}")
        else:
            points.append(item.title)
    return "\n".join(points)


def _knowledge_reference(item: KnowledgeItem) -> dict[str, str | list[str] | bool]:
    return {
        "knowledge_id": str(item.knowledge_id),
        "item_type": item.item_type.value,
        "title": item.title,
        "category": item.category,
        "grade": item.grade or "",
        "subject": item.subject or "",
        "objection": item.objection or "",
        "talking_points": item.talking_points or "",
        "script": item.script or "",
        "source_file": item.source_file or "",
        "tags": item.tags,
        "is_active": item.is_active,
    }


def _apply_knowledge_context(
    db: Session,
    raw_json: dict[str, Any],
    objection: PrimaryObjection,
    context: dict[str, str],
) -> dict[str, Any]:
    matched_items = recommend_knowledge_items(
        db=db,
        grade=context["grade"],
        subject=context["subject"],
        school_name=context["school"],
        objection=objection.value,
        keyword=context["score_level"],
        course_type=context.get("course_type_code"),
        limit=5,
    )
    selected_course_type = context.get("course_type_code") or ""
    if not matched_items:
        raw_json["knowledge_tip"] = raw_json.get("knowledge_tip")
        raw_json["matched_knowledge"] = []
        return raw_json

    def course_script_allowed(script: str) -> bool:
        selected = selected_course_type
        if not selected or selected == "undecided":
            return not any(term in script for terms in COURSE_TYPE_TERMS.values() for term in terms)
        conflicting_terms = [
            term
            for course_type, terms in COURSE_TYPE_TERMS.items()
            if course_type != selected
            for term in terms
        ]
        return not any(term in script for term in conflicting_terms)

    sales_item = next(
        (
            item
            for item in matched_items
            if item.objection == objection.value and item.script and course_script_allowed(item.script)
        ),
        None,
    )
    if sales_item:
        raw_json["recommended_script"] = sales_item.script
        raw_json["confidence_feedback"] = sales_item.confidence_feedback or raw_json.get("confidence_feedback")

    knowledge_tip = _knowledge_summary(matched_items)
    if knowledge_tip:
        raw_json["knowledge_tip"] = knowledge_tip
    raw_json["matched_knowledge"] = [_knowledge_reference(item) for item in matched_items]
    raw_json["knowledge_engine_version"] = "v1"
    return raw_json


def build_model_suggestion_input(
    followup: CustomerFollowup,
    context: dict[str, str],
    rule_result: dict[str, Any],
) -> ModelSuggestionInput:
    knowledge_fields = {
        "item_type",
        "title",
        "category",
        "grade",
        "subject",
        "objection",
        "talking_points",
        "script",
    }
    knowledge = [
        {key: value for key, value in item.items() if key in knowledge_fields}
        for item in rule_result.get("matched_knowledge", [])
    ]
    school = context.get("school") or ""
    sensitive_values = (
        school
        if school and school not in {"在读学校", "在读学校未填写"}
        else "",
    )
    safe_knowledge = _redact_model_value(knowledge, sensitive_values)
    safe_rule_suggestion = _redact_model_value(
        {
            "conflict_warning": rule_result.get("conflict_warning"),
            "strategy_direction": rule_result.get("strategy_direction"),
            "recommended_script": rule_result.get("recommended_script"),
            "confidence_feedback": rule_result.get("confidence_feedback"),
            "knowledge_tip": rule_result.get("knowledge_tip"),
        },
        sensitive_values,
    )
    return ModelSuggestionInput(
        primary_objection=followup.primary_objection.value,
        followup_summary=_redact_free_text(
            followup.communication_summary or followup.surface_feedback,
            sensitive_values,
        ),
        customer_context={
            "grade": context["grade"],
            "subject": context["subject"],
            "score_level": context["score_level"],
            "course_type": context.get("course_type", "课程类型未确认"),
        },
        rule_suggestion=safe_rule_suggestion,
        referenced_knowledge=safe_knowledge,
        guardrails=[
            "只提供咨询建议，不修改客户阶段、任务、邀约或成交结果。",
            "不承诺提分、录取或其他无法保证的结果。",
            "输出必须是结构化建议，不补造客户未提供的事实。",
            "客户未确认课程类型时，不得擅自声称是一对一、班课、小班或大班。",
        ],
    )


def _enforce_course_type_guardrail(raw_json: dict[str, Any], context: dict[str, str]) -> dict[str, Any]:
    selected_course_type = context.get("course_type_code") or ""
    if not selected_course_type or selected_course_type == "undecided":
        blocked_terms = [term for terms in COURSE_TYPE_TERMS.values() for term in terms]
    else:
        blocked_terms = [
            term
            for course_type, terms in COURSE_TYPE_TERMS.items()
            if course_type != selected_course_type
            for term in terms
        ]

    fallback = raw_json.get("rule_fallback") or {}
    guarded_fields: list[str] = []
    for field in ("strategy_direction", "recommended_script", "confidence_feedback"):
        value = raw_json.get(field)
        if isinstance(value, str) and any(term in value for term in blocked_terms):
            raw_json[field] = fallback.get(field)
            guarded_fields.append(field)
    if guarded_fields:
        raw_json["course_type_guardrail_applied"] = guarded_fields
    return raw_json


def generate_followup_suggestion(
    db: Session,
    followup: CustomerFollowup,
    model_gateway: SuggestionModelGateway | None = None,
) -> AISuggestion:
    if not followup.is_valid_contact:
        raw_json = {
            "conflict_warning": None,
            "strategy_direction": "无效沟通，建议按 SOP 明日复拨或改微信触达。",
            "recommended_script": None,
            "confidence_feedback": "这次属于无效触达，不必过度消耗精力，按节奏推进即可。",
            "knowledge_tip": None,
        }
        suggestion = AISuggestion(
            followup_id=followup.followup_id,
            customer_id=followup.customer_id,
            suggestion_type=AISuggestionType.FOLLOWUP_STRATEGY,
            raw_json=raw_json,
            strategy_direction=raw_json["strategy_direction"],
            confidence_feedback=raw_json["confidence_feedback"],
            status=AISuggestionStatus.FALLBACK_RULE,
            created_at=datetime.now(timezone.utc),
        )
    else:
        context = _customer_context(db, followup)
        raw_json = _strategy_by_objection(followup.primary_objection, context)
        raw_json = _apply_knowledge_context(db, raw_json, followup.primary_objection, context)
        raw_json["rule_engine_version"] = "v1"
        raw_json["matched_objection"] = followup.primary_objection.value
        raw_json["customer_context"] = context
        gateway = model_gateway or configured_model_gateway()
        usage_guard = evaluate_ai_usage_guard(
            db,
            followup=followup,
            gateway=gateway,
        )
        if usage_guard.allowed:
            enhancement = request_model_enhancement(
                gateway=gateway,
                payload=build_model_suggestion_input(followup, context, raw_json),
                timeout_seconds=settings.ai_model_timeout_seconds,
                prompt_version=settings.ai_prompt_version,
            )
        else:
            enhancement = ModelEnhancementResult(
                attempted=True,
                provider=gateway.provider,
                model_name=gateway.model_name,
                prompt_version=settings.ai_prompt_version,
                error_code=usage_guard.reason,
            )
            raw_json["model_usage_guard"] = {
                "reason": usage_guard.reason,
                "request_count": usage_guard.request_count,
                "token_count": usage_guard.token_count,
            }
        raw_json = merge_model_enhancement(raw_json, enhancement)
        raw_json = _enforce_course_type_guardrail(raw_json, context)
        suggestion = AISuggestion(
            followup_id=followup.followup_id,
            customer_id=followup.customer_id,
            suggestion_type=AISuggestionType.FOLLOWUP_STRATEGY,
            raw_json=raw_json,
            conflict_warning=raw_json["conflict_warning"],
            strategy_direction=raw_json["strategy_direction"],
            recommended_script=raw_json["recommended_script"],
            confidence_feedback=raw_json["confidence_feedback"],
            knowledge_tip=raw_json["knowledge_tip"],
            model_provider=enhancement.provider,
            model_name=enhancement.model_name,
            prompt_version=enhancement.prompt_version,
            latency_ms=enhancement.latency_ms,
            token_input=enhancement.token_input,
            token_output=enhancement.token_output,
            status=(
                AISuggestionStatus.FALLBACK_RULE
                if enhancement.attempted and not enhancement.output
                else AISuggestionStatus.SUCCESS
            ),
            created_at=datetime.now(timezone.utc),
        )

    db.add(suggestion)
    db.commit()
    db.refresh(suggestion)
    return suggestion
