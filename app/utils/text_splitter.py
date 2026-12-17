from dataclasses import dataclass


@dataclass(slots=True)
class TextSplitter:
    """按字符数切块。chunk_size 是每块上限，chunk_overlap 是相邻块的重叠字符数。"""

    chunk_size: int
    chunk_overlap: int

    def split(self, text: str) -> list[str]:
        normalized = text.strip()
        if not normalized:
            return []

        if len(normalized) <= self.chunk_size:
            return [normalized]

        chunks: list[str] = []
        start = 0
        # overlap >= chunk_size 时步长会 <= 0，start 永远不前进 → 死循环，所以兜底 1
        step = max(self.chunk_size - self.chunk_overlap, 1)

        while start < len(normalized):
            end = start + self.chunk_size
            chunks.append(normalized[start:end].strip())
            if end >= len(normalized):
                break
            start += step

        return [chunk for chunk in chunks if chunk]
