"""文档解析：docx 段落 + 表格，PDF 坏文件返回 None。"""

import io

import docx

from app.utils.document_parser import docx_to_text, pdf_to_text


def _build_docx() -> bytes:
    document = docx.Document()
    document.add_heading("售后政策", level=1)
    document.add_paragraph("签收后 7 天内可无理由退货。")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "场景"
    table.cell(0, 1).text = "处理"
    table.cell(1, 0).text = "质量问题"
    table.cell(1, 1).text = "全额退款"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_docx_paragraphs_and_tables_are_extracted():
    text = docx_to_text(_build_docx())
    assert text is not None
    assert "签收后 7 天内可无理由退货" in text
    # 表格要转成 markdown 行，否则规则类文档的内容会整段丢失
    assert "| 质量问题 | 全额退款 |" in text


def test_broken_docx_returns_none():
    assert docx_to_text(b"not a docx at all") is None


def test_broken_pdf_returns_none():
    assert pdf_to_text(b"%PDF-1.4 fake content") is None
