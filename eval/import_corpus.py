"""把原项目电商语料导入重建版的评测知识库（进程内调用，不需要先起服务）。

用法：
    .\\.venv\\Scripts\\python.exe eval\\import_corpus.py
"""

import asyncio
import hashlib
import json
import selectors
import sys
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.main import app

BASE = "http://test"
HEADERS = {"X-API-Key": "rk_dev_demo_key"}
SRC = Path(r"e:\RAG center\rag-center\data\ecommerce")
GOLDEN = Path(r"e:\RAG center\rag-center\eval\datasets\golden_basic_20.json")
OUT = Path(__file__).parent / "datasets" / "ecommerce_kb.json"

KB_NAME = "电商规则库"


async def main() -> int:
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    # 用 gold 里的 expected_documents 当白名单，避开目录里文件名乱码的重复副本
    names = sorted(
        {name for case in golden["cases"] for name in case.get("expected_documents", [])}
    )
    print(f"gold 涉及文档 {len(names)} 篇")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE, timeout=600) as client:
        existing = (await client.get("/api/v1/knowledge-bases", headers=HEADERS)).json()
        kb_id = next((kb["kb_id"] for kb in existing if kb["name"] == KB_NAME), None)
        if kb_id is None:
            resp = await client.post(
                "/api/v1/knowledge-bases",
                headers=HEADERS,
                json={"name": KB_NAME, "description": "原项目 ecommerce 语料，用于检索评测"},
            )
            resp.raise_for_status()
            kb_id = resp.json()["kb_id"]
        print("kb_id:", kb_id)

        ok: list[tuple[str, int]] = []
        failed: list[tuple[str, str]] = []
        for name in names:
            path = SRC / name
            if not path.exists():
                failed.append((name, "文件不存在"))
                continue
            resp = await client.post(
                f"/api/v1/knowledge-bases/{kb_id}/documents",
                headers=HEADERS,
                params={"wait": "true"},  # 评测要确定性：等索引跑完再算结果
                json={"title": name, "content": path.read_text(encoding="utf-8")},
            )
            body = resp.json()
            if resp.status_code == 201 and body.get("status") == 1:
                ok.append((name, body["chunk_count"]))
                print(f"  ok   {name}  chunks={body['chunk_count']}")
            else:
                failed.append((name, f"{resp.status_code} {body.get('error_message')}"))
                print(f"  FAIL {name}  {resp.status_code} {body.get('error_message')}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "kb_id": kb_id,
                "kb_name": KB_NAME,
                "corpus": "data/ecommerce",
                "corpus_hash": hashlib.sha256(
                    "|".join(names).encode("utf-8")
                ).hexdigest()[:12],
                "documents": names,
                "chunk_total": sum(count for _, count in ok),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\n成功 {len(ok)} 篇，失败 {len(failed)} 篇，总块数 {sum(c for _, c in ok)}")
    if failed:
        print("失败明细:", failed)
        return 1
    return 0


if __name__ == "__main__":
    code = asyncio.run(
        main(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
    )
    sys.exit(code)
