import csv
import io
from typing import Literal


TemplateFormat = Literal["md", "csv", "xlsx"]

TEMPLATE_HEADERS = [
    "类型",
    "标题",
    "分类",
    "场景",
    "阶段",
    "抗拒点",
    "年级",
    "科目",
    "学校",
    "主题",
    "正文",
    "策略",
    "话术",
    "沟通要点",
    "诊断问题",
    "推荐动作",
    "来源",
    "标签",
    "优先级",
]

TEMPLATE_ROWS = [
    [
        "销售转化",
        "价格异议价值沟通示例",
        "抗拒处理",
        "家长认为课程价格较高",
        "待成交",
        "price_high",
        "",
        "",
        "",
        "价格异议",
        "先确认家长关注的学习问题，再说明方案与目标的对应关系。",
        "先理解顾虑，再比较方案价值，不使用结果保证或催促成交用语。",
        "我理解您需要慎重比较，我们先看孩子当前最需要解决的问题和方案是否匹配。",
        "确认预算顾虑、决策人和仍需核实的信息。",
        "您目前最担心的是费用压力，还是不确定课程能否匹配孩子？",
        "约定下一次沟通时间，并补充家长关心的方案信息。",
        "机构内部咨询 SOP",
        "价格异议,价值沟通",
        "P1",
    ],
    [
        "学科知识",
        "初中数学方程学习诊断示例",
        "学科诊断",
        "",
        "",
        "",
        "初中",
        "数学",
        "",
        "方程",
        "通过计算准确率、等式理解和应用题建模三个层面判断薄弱点。",
        "先用基础题定位错误类型，再决定是否补计算、概念或建模。",
        "",
        "向家长解释问题位置和建议的学习顺序。",
        "孩子是不会列式，还是列式后容易计算错误？",
        "安排一次学情测评并记录具体错题类型。",
        "教研组学科资料",
        "初中数学,方程,学情诊断",
        "P1",
    ],
]


def _markdown_template() -> bytes:
    blocks = []
    for row in TEMPLATE_ROWS:
        lines = [f"{header}：{value}" for header, value in zip(TEMPLATE_HEADERS, row)]
        blocks.append("```text\n" + "\n".join(lines) + "\n```")
    introduction = "# 知识库导入模板\n\n每个代码块代表一条知识；可删除示例后按相同字段填写。\n\n"
    return (introduction + "\n\n".join(blocks) + "\n").encode("utf-8")


def _csv_template() -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(TEMPLATE_HEADERS)
    writer.writerows(TEMPLATE_ROWS)
    return ("\ufeff" + stream.getvalue()).encode("utf-8")


def _xlsx_template() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "知识导入"
    worksheet.append(TEMPLATE_HEADERS)
    for row in TEMPLATE_ROWS:
        worksheet.append(row)
    for cell in worksheet[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDEFE4")
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    for index, header in enumerate(TEMPLATE_HEADERS, start=1):
        worksheet.column_dimensions[get_column_letter(index)].width = min(max(len(header) + 4, 12), 28)
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def build_import_template(file_format: TemplateFormat) -> tuple[str, str, bytes]:
    if file_format == "md":
        return "knowledge_import_template.md", "text/markdown; charset=utf-8", _markdown_template()
    if file_format == "csv":
        return "knowledge_import_template.csv", "text/csv; charset=utf-8", _csv_template()
    return (
        "knowledge_import_template.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        _xlsx_template(),
    )
