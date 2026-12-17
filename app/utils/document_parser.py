"""把上传的二进制文档（PDF / Word）转成纯文本。

转换失败不抛异常给接口，而是返回 None，让调用方给出明确提示——
用户在页面上传 PDF，最怕的是"提交成功但内容为空"。
"""

import io
import logging

logger = logging.getLogger(__name__)


def pdf_to_text(raw: bytes) -> str | None:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(raw))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 - 坏文件、加密文件都走这里
        logger.warning("PDF 解析失败：%s", exc)
        return None

    text = "\n\n".join(page.strip() for page in pages if page.strip())
    return text or None


def docx_to_text(raw: bytes) -> str | None:
    import docx

    try:
        document = docx.Document(io.BytesIO(raw))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Word 解析失败：%s", exc)
        return None

    paragraphs = [p.text.strip() for p in document.paragraphs if p.text.strip()]

    # 表格里的内容也要，否则规则类文档最容易丢失关键信息
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                paragraphs.append("| " + " | ".join(cells) + " |")

    text = "\n\n".join(paragraphs)
    return text or None
