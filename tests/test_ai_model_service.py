import unittest
from types import SimpleNamespace

from app.models.followup import PrimaryObjection
from app.services.ai_model_service import (
    DisabledModelGateway,
    ModelGatewayResponse,
    ModelSuggestionInput,
    merge_model_enhancement,
    request_model_enhancement,
)
from app.services.ai_service import _enforce_course_type_guardrail, build_model_suggestion_input
from app.services.knowledge_service import knowledge_item_matches_course_type


class SuccessGateway:
    enabled = True
    provider = "test-provider"
    model_name = "test-model"

    def generate(self, payload, timeout_seconds):
        self.payload = payload
        self.timeout_seconds = timeout_seconds
        return ModelGatewayResponse(
            output={
                "strategy_direction": "模型增强后的策略",
                "recommended_script": "模型增强后的建议话术",
                "confidence_feedback": "模型增强后的信心反馈",
            },
            token_input=120,
            token_output=80,
        )


class TimeoutGateway:
    enabled = True
    provider = "timeout-provider"
    model_name = "timeout-model"

    def generate(self, payload, timeout_seconds):
        raise TimeoutError


class InvalidOutputGateway:
    enabled = True
    provider = "invalid-provider"
    model_name = "invalid-model"

    def generate(self, payload, timeout_seconds):
        return ModelGatewayResponse(output={"customer_stage": "won"})


def model_input() -> ModelSuggestionInput:
    return ModelSuggestionInput(
        primary_objection="price_high",
        followup_summary="家长关注价格，希望先了解方案价值。",
        customer_context={"grade": "初二", "subject": "数学", "score_level": "基础薄弱"},
        rule_suggestion={"strategy_direction": "规则策略"},
        guardrails=["不得修改业务状态"],
    )


class AIModelServiceTestCase(unittest.TestCase):
    def test_successful_model_output_only_replaces_advisory_fields(self) -> None:
        gateway = SuccessGateway()
        enhancement = request_model_enhancement(
            gateway=gateway,
            payload=model_input(),
            timeout_seconds=6,
            prompt_version="test-v1",
        )
        rule_result = {
            "conflict_warning": "规则风险提示必须保留",
            "strategy_direction": "规则策略",
            "recommended_script": "规则话术",
            "confidence_feedback": "规则反馈",
            "matched_knowledge": [{"knowledge_id": "knowledge-1"}],
        }
        merged = merge_model_enhancement(rule_result, enhancement)

        self.assertEqual(merged["strategy_direction"], "模型增强后的策略")
        self.assertEqual(merged["conflict_warning"], "规则风险提示必须保留")
        self.assertEqual(merged["matched_knowledge"], rule_result["matched_knowledge"])
        self.assertEqual(merged["rule_fallback"]["recommended_script"], "规则话术")
        self.assertEqual(enhancement.token_input, 120)
        self.assertEqual(enhancement.token_output, 80)
        self.assertEqual(gateway.timeout_seconds, 6)

    def test_timeout_and_invalid_output_keep_rule_result(self) -> None:
        rule_result = {"strategy_direction": "规则策略", "recommended_script": "规则话术"}
        cases = [
            (TimeoutGateway(), "timeout"),
            (InvalidOutputGateway(), "invalid_output"),
        ]
        for gateway, expected_error in cases:
            with self.subTest(expected_error=expected_error):
                enhancement = request_model_enhancement(
                    gateway=gateway,
                    payload=model_input(),
                    timeout_seconds=1,
                    prompt_version="test-v1",
                )
                merged = merge_model_enhancement(rule_result, enhancement)
                self.assertEqual(enhancement.error_code, expected_error)
                self.assertEqual(merged["strategy_direction"], "规则策略")
                self.assertEqual(merged["recommended_script"], "规则话术")
                self.assertEqual(merged["model_fallback_reason"], expected_error)

    def test_disabled_gateway_does_not_attempt_model_call(self) -> None:
        enhancement = request_model_enhancement(
            gateway=DisabledModelGateway(),
            payload=model_input(),
            timeout_seconds=8,
            prompt_version="test-v1",
        )
        self.assertFalse(enhancement.attempted)
        self.assertIsNone(enhancement.output)
        self.assertIsNone(enhancement.error_code)

    def test_model_input_excludes_customer_identity_and_school(self) -> None:
        followup = SimpleNamespace(
            primary_objection=PrimaryObjection.PRICE_HIGH,
            communication_summary="家长关注价格，联系电话 13912345678，邮箱 parent@example.com。",
            surface_feedback="价格偏高。",
        )
        payload = build_model_suggestion_input(
            followup=followup,
            context={
                "grade": "初二",
                "subject": "数学",
                "school": "不应发送的学校",
                "score_level": "基础薄弱",
            },
            rule_result={
                "strategy_direction": "规则策略",
                "matched_knowledge": [
                    {
                        "knowledge_id": "knowledge-1",
                        "title": "价格沟通",
                        "category": "抗拒处理",
                        "phone": "不应发送的手机号",
                    }
                ],
            },
        )
        self.assertNotIn("school", payload.customer_context)
        self.assertNotIn("phone", payload.referenced_knowledge[0])
        self.assertEqual(payload.customer_context["grade"], "初二")
        self.assertNotIn("13912345678", payload.followup_summary)
        self.assertNotIn("parent@example.com", payload.followup_summary)
        self.assertIn("[手机号已隐藏]", payload.followup_summary)

    def test_course_type_guardrail_reverts_unconfirmed_one_to_one_claim(self) -> None:
        result = _enforce_course_type_guardrail(
            {
                "strategy_direction": "建议直接推一对一课程",
                "recommended_script": "我们的一对一方案更适合孩子。",
                "confidence_feedback": "继续推进",
                "rule_fallback": {
                    "strategy_direction": "先确认课程类型",
                    "recommended_script": "先做测评，再判断适合的课程安排。",
                    "confidence_feedback": "继续推进",
                },
            },
            {"course_type_code": "undecided"},
        )
        self.assertEqual(result["strategy_direction"], "先确认课程类型")
        self.assertNotIn("一对一", result["recommended_script"])
        self.assertEqual(
            set(result["course_type_guardrail_applied"]),
            {"strategy_direction", "recommended_script"},
        )

    def test_knowledge_course_type_filter_uses_customer_choice(self) -> None:
        item = SimpleNamespace(
            title="初二数学一对一方案",
            content="",
            script="适合一对一辅导",
            talking_points="",
            strategy="",
        )
        self.assertFalse(knowledge_item_matches_course_type(item, None))
        self.assertFalse(knowledge_item_matches_course_type(item, "undecided"))
        self.assertFalse(knowledge_item_matches_course_type(item, "group_class"))
        self.assertTrue(knowledge_item_matches_course_type(item, "one_to_one"))


if __name__ == "__main__":
    unittest.main()
