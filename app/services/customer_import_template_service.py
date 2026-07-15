import csv
import io
from typing import Literal


TemplateFormat = Literal["csv", "xlsx"]

TEMPLATE_HEADERS = [
    "家长姓名",
    "学生姓名",
    "联系电话",
    "年级",
    "意向科目",
    "当前学校",
    "微信号",
    "客户来源",
    "目标校区",
    "成绩层级",
    "学习现状",
]

TEMPLATE_ROWS = [
    ["张女士", "张同学", "13900000001", "初二", "数学", "示例中学", "wx_example_01", "广告线索", "中心校区", "基础薄弱", "方程与计算容易出错"],
    ["李先生", "李同学", "13900000002", "高一", "英语", "示例高中", "", "家长转介绍", "", "中等", "阅读速度较慢"],
]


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
    worksheet.title = "客户导入"
    worksheet.append(TEMPLATE_HEADERS)
    for row in TEMPLATE_ROWS:
        worksheet.append(row)
    for cell in worksheet[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDEFE4")
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    for index, header in enumerate(TEMPLATE_HEADERS, start=1):
        worksheet.column_dimensions[get_column_letter(index)].width = min(max(len(header) + 6, 14), 28)
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def build_customer_import_template(file_format: TemplateFormat) -> tuple[str, str, bytes]:
    if file_format == "csv":
        return "customer_import_template.csv", "text/csv; charset=utf-8", _csv_template()
    return (
        "customer_import_template.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        _xlsx_template(),
    )
