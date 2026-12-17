"""结构化切块的边界测试：标题层级、表格拆块、header_path 正确性。"""

from app.utils.markdown_chunker import chunk_markdown, parse_markdown


def test_parse_markdown_builds_header_path():
    text = "# 套餐配额\n\n## QPS 上限\n\n内容 A\n\n### 突发流量\n\n内容 B\n\n## 日检索量\n\n内容 C"
    sections = parse_markdown(text)

    paths = [" > ".join(section.header_path) for section in sections]
    # 只有标题、没有正文的层级不产块（否则会塞进一堆空块）
    assert "套餐配额" not in paths
    assert "套餐配额 > QPS 上限" in paths
    assert "套餐配额 > QPS 上限 > 突发流量" in paths
    # 同级标题要先把 2 级及更深的弹掉，不能出现「QPS 上限 > 日检索量」
    assert "套餐配额 > 日检索量" in paths


def test_hash_count_maps_to_level():
    # # 越少层级越高：### 属于 3 级，应该挂在 1、2 级下面
    text = "# 一\n\n## 二\n\n### 三\n\n正文"
    sections = parse_markdown(text)
    deepest = max(sections, key=lambda item: len(item.header_path))
    assert deepest.header_path == ["一", "二", "三"]


def test_chunk_markdown_keeps_header_path():
    text = "# 会员\n\n## 积分\n\n消费 1 元得 1 积分。"
    pieces = chunk_markdown(text, chunk_size=800, table_max_rows=10)
    assert pieces
    assert " > ".join(pieces[-1].header_path) == "会员 > 积分"


def test_long_table_split_repeats_header():
    rows = "\n".join(f"| pro{i} | {i} | {i * 100} |" for i in range(1, 13))
    text = f"# 配额\n\n| 套餐 | QPS | 日检索量 |\n| --- | --- | --- |\n{rows}"
    pieces = chunk_markdown(text, chunk_size=200, table_max_rows=5)

    table_pieces = [piece for piece in pieces if "| 套餐 |" in piece.text]
    assert len(table_pieces) >= 2, "超过行数上限的表格应该被拆成多块"
    # 每块都要带表头，否则检索拿到的只是一堆孤立的数字
    assert all("【表头】" in piece.text for piece in table_pieces)


def test_empty_content_returns_no_pieces():
    assert chunk_markdown("   \n\n  ", chunk_size=800, table_max_rows=10) == []
