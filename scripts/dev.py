"""开发启动入口。

Windows 上 uvicorn 会硬编码 ProactorEventLoop，而 psycopg 的异步模式不支持它，
所以这里自己传 loop_factory=SelectorEventLoop。Linux/Docker 上不需要这一步。
"""

import asyncio
import selectors

import uvicorn


def loop_factory():
    return asyncio.SelectorEventLoop(selectors.SelectSelector())


def main() -> None:
    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=8000, log_level="info")
    server = uvicorn.Server(config)
    asyncio.run(server.serve(), loop_factory=loop_factory)


if __name__ == "__main__":
    main()
