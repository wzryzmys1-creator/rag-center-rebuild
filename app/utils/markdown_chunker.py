import re
from dataclasses import dataclass

# 行首 1~6 个 #，后面必须跟空格，否则 "#hashtag" 也会被当成标题
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass(slots=True)
class Section:
    """一个小节：它的章节路径 + 这一节自己的正文（不含标题行）。"""

    header_path: list[str]
    body: str

    @property
    def header_text(self) -> str:
        return " > ".join(self.header_path)


@dataclass(slots=True)
class ChunkPiece:
    header_path: list[str]
    text: str


def parse_markdown(text: str) -> list[Section]:
    sections: list[Section] = []
    stack: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        body = "\n".join(buffer).strip()
        if body:
            sections.append(Section(header_path=list(stack), body=body))
        buffer.clear()

    for line in text.splitlines():
        match = HEADING_RE.match(line)
        if match:
            flush()
            level = len(match.group(1))
            title = match.group(2).strip()
            # 栈长度就是当前层级：先把更深的层级砍掉，再压入自己
            stack = stack[: level - 1]
            stack.append(title)
            continue
        buffer.append(line)

    flush()
    return sections


def _blocks(body: str) -> list[str]:
    """按空行切块；代码块（```）和表格（| 开头）保持整体，内部不切。"""
    blocks: list[str] = []
    current: list[str] = []
    in_fence = False

    def flush() -> None:
        text = "\n".join(current).strip()
        if text:
            blocks.append(text)
        current.clear()

    for line in body.splitlines():
        stripped = line.strip()

        if in_fence:
            current.append(line)
            if stripped.startswith("```"):
                in_fence = False
                flush()
            continue

        if stripped.startswith("```"):
            flush()
            in_fence = True
            current.append(line)
            continue

        if stripped.startswith("|"):
            # 表格紧贴上一段文字时，先让上一段收尾
            if current and not current[0].strip().startswith("|"):
                flush()
            current.append(line)
            continue

        if not stripped:
            flush()
            continue

        # 表格结束：遇到非表格行先收尾
        if current and current[0].strip().startswith("|"):
            flush()
        current.append(line)

    flush()
    return blocks


def _is_table_separator(line: str) -> bool:
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    return bool(cells) and all(cell and set(cell) <= {"-", ":"} for cell in cells)


def _table_header_summary(header_line: str) -> str:
    cells = [cell.strip() for cell in header_line.strip().strip("|").split("|")]
    cells = [cell for cell in cells if cell]
    return f"【表头】{' | '.join(cells)}" if cells else ""


def _split_table(block: str, chunk_size: int, max_rows: int) -> list[str]:
    """表格整体放得下就一块；放不下按数据行分组，每块重复表头。"""
    lines = [line for line in block.splitlines() if line.strip()]
    if not lines:
        return []

    header_line = lines[0]
    rest = lines[1:]
    # 走 data 之前先跳过 | --- | --- | 分隔行
    data_rows = rest[1:] if rest and _is_table_separator(rest[0]) else rest
    summary = _table_header_summary(header_line)

    full_table = "\n".join(lines)
    if len(full_table) <= chunk_size:
        return [f"{summary}\n{full_table}" if summary else full_table]

    def build(rows: list[str]) -> str:
        body = "\n".join([header_line, *rows])
        return f"{summary}\n{body}" if summary else body

    pieces: list[str] = []
    for start in range(0, max(len(data_rows), 1), max_rows):
        group = data_rows[start : start + max_rows]
        if not group and pieces:
            break
        candidate = build(group)
        # 行数已经压到上限还超长，就退化到一行一块，绝不按字符硬切
        if len(candidate) > chunk_size and len(group) > 1:
            pieces.extend(build([row]) for row in group)
            continue
        pieces.append(candidate)

    return pieces


def chunk_markdown(
    text: str, chunk_size: int, table_max_rows: int = 10
) -> list[ChunkPiece]:
    """按「小节 → 段落」两级切。表格单独走行数切分，每个表格块重复表头。"""
    pieces: list[ChunkPiece] = []

    for section in parse_markdown(text):
        buffer: list[str] = []
        size = 0

        def flush() -> None:
            nonlocal buffer, size
            if buffer:
                pieces.append(ChunkPiece(section.header_path, "\n".join(buffer)))
                buffer, size = [], 0

        for block in _blocks(section.body):
            if block.lstrip().startswith("|"):
                flush()
                for table_text in _split_table(block, chunk_size, table_max_rows):
                    pieces.append(ChunkPiece(section.header_path, table_text))
                continue

            block_size = len(block) + 1
            if buffer and size + block_size > chunk_size:
                flush()
            buffer.append(block)
            size += block_size

        flush()

    return pieces
