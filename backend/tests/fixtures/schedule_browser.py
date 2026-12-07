"""启动定时简报浏览器验收用的本地 SMTP 收件服务。"""

import asyncio

from tests.fixtures.notify_servers import mock_smtp


async def serve() -> None:
    async with mock_smtp(port=2525):
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(serve())
