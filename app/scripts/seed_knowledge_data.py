import re
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.knowledge import KnowledgeItem, KnowledgeItemType

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SEED_DIR = PROJECT_ROOT / "context-pack" / "knowledge-base" / "seed-data"

SEED_FILES = [
    ("sales_knowledge_seed_v1.md", KnowledgeItemType.SALES),
    ("class_strategy_seed_v1.md", KnowledgeItemType.SALES),
    ("subject_knowledge_seed_v1.md", KnowledgeItemType.SUBJECT),
    ("student_psychology_seed_v1.md", KnowledgeItemType.STUDENT_PSYCHOLOGY),
    ("jinjiang_school_info_seed_v1.md", KnowledgeItemType.SCHOOL_INFO),
]


def _parse_text_blocks(content: str) -> list[dict[str, str]]:
    blocks = re.findall(r"```text\s*(.*?)```", content, flags=re.DOTALL)
    items: list[dict[str, str]] = []
    for block in blocks:
        payload: dict[str, str] = {}
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if not line or "：" not in line:
                continue
            key, value = line.split("：", 1)
            payload[key.strip()] = value.strip()
        if payload.get("title"):
            items.append(payload)
    return items


def _priority(payload: dict[str, str]) -> str:
    return payload.get("priority") or "P1"


def _tags(*values: str | None) -> list[str]:
    tags: list[str] = []
    for value in values:
        if not value:
            continue
        for part in re.split(r"[/、,，\s]+", value):
            tag = part.strip()
            if tag and tag not in tags:
                tags.append(tag)
    return tags[:8]


def _sales_payload(payload: dict[str, str], source_file: str) -> dict[str, Any]:
    return {
        "item_type": KnowledgeItemType.SALES,
        "title": payload["title"],
        "category": payload.get("category") or "销售转化",
        "scenario": payload.get("scenario"),
        "stage": payload.get("stage"),
        "objection": payload.get("objection"),
        "parent_expression": payload.get("parent_expression"),
        "real_reason": payload.get("real_reason"),
        "wrong_way": payload.get("wrong_way"),
        "strategy": payload.get("strategy"),
        "script": payload.get("script"),
        "next_action": payload.get("next_action"),
        "confidence_feedback": payload.get("confidence_feedback"),
        "source_file": source_file,
        "tags": _tags(payload.get("category"), payload.get("objection"), payload.get("scenario")),
        "priority": _priority(payload),
    }


def _subject_payload(payload: dict[str, str], source_file: str) -> dict[str, Any]:
    content_parts = [
        payload.get("student_feature"),
        payload.get("common_problem"),
        payload.get("consultant_explanation"),
    ]
    content = "\n".join(part for part in content_parts if part)
    return {
        "item_type": KnowledgeItemType.SUBJECT,
        "title": payload["title"],
        "category": payload.get("category") or "学科知识",
        "grade": payload.get("grade"),
        "subject": payload.get("subject"),
        "topic": payload.get("topic"),
        "content": content or payload.get("consultant_explanation"),
        "diagnostic_questions": payload.get("diagnostic_questions"),
        "talking_points": payload.get("talking_points"),
        "source_file": source_file,
        "tags": _tags(payload.get("category"), payload.get("grade"), payload.get("subject"), payload.get("topic")),
        "priority": _priority(payload),
    }


def _psychology_payload(payload: dict[str, str], source_file: str) -> dict[str, Any]:
    grade = payload.get("grade_range")
    content_parts = [
        payload.get("psychology_feature"),
        payload.get("learning_behavior"),
        payload.get("consultant_explanation"),
    ]
    content = "\n".join(part for part in content_parts if part)
    return {
        "item_type": KnowledgeItemType.STUDENT_PSYCHOLOGY,
        "title": payload["title"],
        "category": "学生心理",
        "grade": grade,
        "topic": payload.get("psychology_feature"),
        "parent_expression": payload.get("parent_expression"),
        "content": content,
        "recommended_action": payload.get("recommended_action"),
        "talking_points": payload.get("low_pressure_script") or payload.get("recommended_action"),
        "script": payload.get("low_pressure_script"),
        "source_file": source_file,
        "tags": _tags("学生心理", grade, payload.get("psychology_feature")),
        "priority": _priority(payload),
    }


def _school_payload(payload: dict[str, str], source_file: str) -> dict[str, Any]:
    return {
        "item_type": KnowledgeItemType.SCHOOL_INFO,
        "title": payload["title"],
        "category": payload.get("category") or "学校信息",
        "grade": payload.get("grade"),
        "subject": "通用",
        "school_name": payload.get("school_name"),
        "topic": payload.get("topic") or "学校概况与咨询提示",
        "content": payload.get("content"),
        "talking_points": payload.get("talking_points"),
        "diagnostic_questions": payload.get("diagnostic_questions"),
        "recommended_action": payload.get("recommended_action"),
        "source_file": payload.get("source_url") or source_file,
        "tags": _tags("锦江区", payload.get("category"), payload.get("grade"), payload.get("school_name")),
        "priority": _priority(payload),
    }


def _normalize_payload(payload: dict[str, str], item_type: KnowledgeItemType, source_file: str) -> dict[str, Any]:
    if item_type == KnowledgeItemType.SALES:
        return _sales_payload(payload, source_file)
    if item_type == KnowledgeItemType.SUBJECT:
        return _subject_payload(payload, source_file)
    if item_type == KnowledgeItemType.SCHOOL_INFO:
        return _school_payload(payload, source_file)
    return _psychology_payload(payload, source_file)


def load_seed_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for file_name, item_type in SEED_FILES:
        path = SEED_DIR / file_name
        content = path.read_text(encoding="utf-8")
        for payload in _parse_text_blocks(content):
            items.append(_normalize_payload(payload, item_type, file_name))
    return items


def main() -> None:
    db = SessionLocal()
    created = 0
    skipped = 0
    try:
        for payload in load_seed_items():
            existing = db.scalar(
                select(KnowledgeItem).where(
                    KnowledgeItem.title == payload["title"],
                    KnowledgeItem.item_type == payload["item_type"],
                    KnowledgeItem.is_deleted.is_(False),
                )
            )
            if existing:
                skipped += 1
                continue
            db.add(KnowledgeItem(**payload))
            created += 1
        db.commit()
        print(f"Knowledge seed complete. created={created}, skipped={skipped}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
