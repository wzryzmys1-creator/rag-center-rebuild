"""生产启动入口（Linux 服务器 / systemd 守护）。

和 scripts/dev.py 的区别：
    dev.py  绑 127.0.0.1，只给本机调试
    serve   绑 0.0.0.0，端口可用环境变量覆盖，供公网访问

Linux 上不需要手动指定事件循环（默认就是 Selector），
这里保留 loop_factory 是为了让同一个文件在 Windows 上也能直接跑。
"""

import asyncio
import os
import selectors

import uvicorn


def loop_factory():
    return asyncio.SelectorEventLoop(selectors.SelectSelector())


def main() -> None:
    config = uvicorn.Config(
        "app.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8080")),
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
    server = uvicorn.Server(config)
    asyncio.run(server.serve(), loop_factory=loop_factory)


if __name__ == "__main__":
    main()
