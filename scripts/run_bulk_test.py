"""バルク書き込みタスク（w3 一括INSERT / w4 条件一括UPDATE）だけを両サーバーで再テストする。

  python -m scripts.run_bulk_test                  # 両サーバー
  python -m scripts.run_bulk_test --server cdata_connect_ai

各タスクを REPEATS 回実行し、正答率・呼出回数・トークン・コストを集計。
w3 は実際に作成された件数（マーカー別）も照合する。
"""
from __future__ import annotations

import argparse
import asyncio
import os
from collections import Counter, defaultdict
from statistics import median

import anthropic
from anthropic.lib.tools.mcp import async_mcp_tool

from benchmark import config
from benchmark.mcp_clients import open_session
from benchmark.runner import run_write_task
from benchmark.write_tasks import WRITE_TASKS, find_by_prefix, _v

BULK_IDS = {"w3_bulk_insert", "w4_bulk_update"}


def _client_for(server):
    key = os.environ.get(server.api_key_env) if server.api_key_env else None
    if key:
        print(f"[{server.name}] 専用APIキー({server.api_key_env})を使用")
        return anthropic.AsyncAnthropic(api_key=key)
    return anthropic.AsyncAnthropic()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="all",
                    choices=["all"] + [s.name for s in config.SERVERS])
    args = ap.parse_args()

    servers = config.SERVERS if args.server == "all" else [
        s for s in config.SERVERS if s.name == args.server
    ]
    kc = next(s for s in config.SERVERS if s.name == "kintone_native")
    bulk = [w for w in WRITE_TASKS if w.id in BULK_IDS]

    results = []
    for server in servers:
        client = _client_for(server)
        async with client:
            async with open_session(server) as session:
                tools = [async_mcp_tool(t, session) for t in (await session.list_tools()).tools]
                async with open_session(kc) as control:
                    for wt in bulk:
                        for r in range(config.REPEATS):
                            m = await run_write_task(client, tools, control, server.name, wt, r)
                            results.append(m)
                            print(f"[{server.name}] {wt.id} #{r}: correct={m.correct} "
                                  f"calls={m.tool_calls} iters={m.iterations} "
                                  f"tok={m.total_tokens} {m.latency_s}s")

    # サマリー
    agg = defaultdict(list)
    for m in results:
        agg[(m.server, m.task_id)].append(m)
    print("\n=== サマリー ===")
    for (s, t), ms in sorted(agg.items()):
        corr = [x.correct for x in ms if x.correct is not None]
        rate = round(sum(1 for c in corr if c) / len(corr), 3) if corr else None
        print(f"{s:16} {t:16} correct_rate={rate} "
              f"calls_med={median(x.tool_calls for x in ms)} "
              f"tok_med={int(median(x.total_tokens for x in ms))} "
              f"cost_sum=${sum(x.cost_usd for x in ms):.3f}")

    # w3 実作成件数（マーカー別）
    print("\n=== w3 実作成件数（マーカー別）===")
    async with open_session(kc) as control:
        for server in servers:
            recs = await find_by_prefix(control, f"BENCH-{server.name}-w3_bulk_insert-")
            c = Counter((_v(r, "タイトル") or "").rsplit("-", 1)[0] for r in recs)
            for marker, cnt in sorted(c.items()):
                print(f"  {marker} : {cnt}件 {'✅' if cnt == 150 else '← 不一致'}")


if __name__ == "__main__":
    asyncio.run(main())
