"""MCP サーバーへの接続。トランスポート（stdio / http / sse）を吸収し、
初期化済みの ClientSession を提供する。
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from .config import ServerConfig


@asynccontextmanager
async def open_session(server: ServerConfig):
    """ServerConfig からトランスポートに応じて初期化済み ClientSession を開く。"""
    if server.transport == "stdio":
        # 現在の環境変数（PATH 等。node のシバン解決に必要）を引き継ぎ、
        # server.env の非空の値だけを上書きする（空文字は渡さない＝未設定扱い）。
        env = dict(os.environ)
        for k, v in server.env.items():
            if v:
                env[k] = v
        params = StdioServerParameters(command=server.command, args=server.args, env=env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    elif server.transport == "http":
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(server.url, headers=server.headers) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    elif server.transport == "sse":
        from mcp.client.sse import sse_client

        async with sse_client(server.url, headers=server.headers) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    else:
        raise ValueError(f"未知のトランスポート: {server.transport}")


async def list_tool_schemas(session: ClientSession) -> list[dict[str, Any]]:
    """MCP のツール一覧を Anthropic の tools 形式（count_tokens 用）に変換する。"""
    result = await session.list_tools()
    return [
        {
            "name": t.name,
            "description": t.description or "",
            "input_schema": t.inputSchema,
        }
        for t in result.tools
    ]
