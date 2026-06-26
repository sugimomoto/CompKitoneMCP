"""疎通確認スクリプト。

各 MCP サーバーに接続してツール一覧を取得し、件数とツール名を表示する。
ANTHROPIC_API_KEY が設定されていれば、ツール定義のトークンオーバーヘッドも実測する。

  python -m scripts.check_connection
"""
from __future__ import annotations

import asyncio
import os

from benchmark import config
from benchmark.mcp_clients import list_tool_schemas, open_session


async def check_one(server) -> None:
    print(f"\n=== {server.name} ({server.transport}) ===")
    try:
        async with open_session(server) as session:
            schemas = await list_tool_schemas(session)
            print(f"接続OK / ツール数 = {len(schemas)}")
            for s in schemas:
                print(f"  - {s['name']}")

            if os.environ.get("ANTHROPIC_API_KEY"):
                import anthropic

                from benchmark.runner import measure_tool_overhead

                async with anthropic.AsyncAnthropic() as client:
                    overhead = await measure_tool_overhead(client, schemas)
                print(f"ツール定義オーバーヘッド = {overhead} tokens")
            else:
                print("（ANTHROPIC_API_KEY 未設定のためトークン計測はスキップ）")
    except Exception as e:
        print(f"スキップ/失敗: {type(e).__name__}: {e}")


async def main() -> None:
    for server in config.SERVERS:
        await check_one(server)


if __name__ == "__main__":
    asyncio.run(main())
