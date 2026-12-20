# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp==1.30.0", "httpx>=0.28,<1"]
# ///
"""Read-only end-to-end smoke check using the official MCP client over stdio."""

import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run():
    config = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("server.py"))],
        env={k: os.environ[k] for k in ("SUBLARR_URL", "SUBLARR_MCP_TOKEN")},
    )
    async with (
        stdio_client(config) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = {x.name for x in (await session.list_tools()).tools}
        assert {"overview", "library", "activity", "wanted", "repair_status"} <= tools
        assert not tools.intersection({"approve", "delete", "exec", "download"})
        print("Tools:", sorted(tools))
        for tool, params in [
            ("overview", {}),
            ("wanted", {"limit": 1}),
            ("activity", {"limit": 1}),
            ("library", {"limit": 1}),
            ("repair_status", {}),
            ("check_text", {"text": "Привет мир", "language": "uk"}),
            ("repair_preview", {"limit": 1}),
        ]:
            if tool not in tools:
                continue
            result = await session.call_tool(tool, params)
            assert not result.isError, tool
            if tool == "repair_preview":
                assert (
                    result.structuredContent["changed"] == 0
                    and result.structuredContent["warning"]
                )
            print(tool, "OK")


if __name__ == "__main__":
    asyncio.run(run())
