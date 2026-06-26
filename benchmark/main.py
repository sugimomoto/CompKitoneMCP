"""エントリポイント。全タスク（読み取り＋書き込み）×サーバーを実行し、CSV/グラフを出力する。

  python -m benchmark.main                      # 両サーバー
  python -m benchmark.main --server cdata_connect_ai   # CData のみ（コスト分離計測）
  python -m benchmark.main --server kintone_native     # kintone のみ
  python -m benchmark.main --no-write           # 読み取りのみ

サーバーごとに別 Anthropic API キー（config の api_key_env）を使えるので、
Anthropic 側の課金もサーバー単位で分離して正確に計測できる。
出力は results/<server>/ に個別、results/ に統合。
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import os
from collections import defaultdict
from pathlib import Path
from statistics import median

import anthropic
from anthropic.lib.tools.mcp import async_mcp_tool

from . import config
from .ground_truth import compute_ground_truth
from .mcp_clients import list_tool_schemas, open_session
from .metrics import RunMetrics, to_row
from .runner import measure_tool_overhead, run_task, run_write_task, verify
from .tasks import TASKS
from .write_tasks import WRITE_TASKS

OUT = Path(__file__).resolve().parent.parent / "results"


def _client_for(server) -> anthropic.AsyncAnthropic:
    """サーバー専用 API キーがあればそれを、無ければ既定（ANTHROPIC_API_KEY）を使う。"""
    key = os.environ.get(server.api_key_env) if server.api_key_env else None
    if key:
        print(f"[{server.name}] 専用APIキー({server.api_key_env})を使用")
        return anthropic.AsyncAnthropic(api_key=key)
    return anthropic.AsyncAnthropic()


async def run_server(
    client: anthropic.AsyncAnthropic, server, truths: dict, control, do_write: bool
) -> tuple[list[RunMetrics], dict]:
    """1サーバーに接続し、ツール定義オーバーヘッド計測 → 読み取りタスク → 書き込みタスク。"""
    rows: list[RunMetrics] = []
    async with open_session(server) as session:
        schemas = await list_tool_schemas(session)
        overhead = await measure_tool_overhead(client, schemas)
        meta = {"tool_count": len(schemas), "tool_overhead_tokens": overhead}
        print(f"[{server.name}] ツール数={len(schemas)} 定義オーバーヘッド={overhead} tokens")

        result = await session.list_tools()
        runner_tools = [async_mcp_tool(t, session) for t in result.tools]

        for task in TASKS:
            for r in range(config.REPEATS):
                m = await run_task(client, runner_tools, server.name, task, r)
                m.correct = await verify(client, task, m.final_text, truths)
                _log(task.id, r, m)
                rows.append(m)

        if do_write and control is not None:
            for wtask in WRITE_TASKS:
                for r in range(config.REPEATS):
                    m = await run_write_task(client, runner_tools, control, server.name, wtask, r)
                    _log(wtask.id, r, m)
                    rows.append(m)
    return rows, meta


def _log(task_id: str, r: int, m: RunMetrics) -> None:
    status = "OK " if m.success else "ERR"
    print(
        f"  {task_id} #{r} {status} calls={m.tool_calls} tok={m.total_tokens} "
        f"{m.latency_s}s correct={m.correct}" + (f"  <{m.error}>" if m.error else "")
    )


def summarize(rows: list[RunMetrics], server_meta: dict) -> tuple[list[dict], list[dict]]:
    groups: dict[tuple[str, str], list[RunMetrics]] = defaultdict(list)
    for m in rows:
        groups[(m.server, m.task_id)].append(m)

    def med(ms: list[RunMetrics], attr: str):
        vals = [getattr(x, attr) for x in ms] or [0]
        return median(vals)

    per_task: list[dict] = []
    for (server, task_id), ms in sorted(groups.items()):
        oks = [x for x in ms if x.success] or ms
        corr = [x.correct for x in ms if x.correct is not None]
        per_task.append({
            "server": server,
            "task_id": task_id,
            "n": len(ms),
            "success_rate": round(sum(x.success for x in ms) / len(ms), 3),
            "correct_rate": round(sum(1 for c in corr if c) / len(corr), 3) if corr else None,
            "latency_med": round(med(oks, "latency_s"), 3),
            "tool_calls_med": med(oks, "tool_calls"),
            "input_tokens_med": med(oks, "input_tokens"),
            "output_tokens_med": med(oks, "output_tokens"),
            "total_tokens_med": med(oks, "total_tokens"),
            "cost_med": round(med(oks, "cost_usd"), 6),
        })

    per_server: list[dict] = []
    by_server: dict[str, list[dict]] = defaultdict(list)
    for r in per_task:
        by_server[r["server"]].append(r)
    for server, rs in sorted(by_server.items()):
        meta = server_meta.get(server, {})
        srows = [m for m in rows if m.server == server]
        per_server.append({
            "server": server,
            "tool_count": meta.get("tool_count"),
            "tool_overhead_tokens": meta.get("tool_overhead_tokens"),
            "avg_tool_calls": round(sum(r["tool_calls_med"] for r in rs) / len(rs), 2),
            "avg_total_tokens": round(sum(r["total_tokens_med"] for r in rs) / len(rs), 1),
            "avg_latency_s": round(sum(r["latency_med"] for r in rs) / len(rs), 3),
            "sum_cost_usd": round(sum(r["cost_med"] for r in rs), 6),
            "actual_cost_usd": round(sum(m.cost_usd for m in srows), 6),  # 全ラン実コスト合計
            "avg_success_rate": round(sum(r["success_rate"] for r in rs) / len(rs), 3),
        })

    return per_task, per_server


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"  CSV: {path}")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="all",
                    choices=["all"] + [s.name for s in config.SERVERS])
    ap.add_argument("--no-write", action="store_true", help="書き込み(INSERT/UPDATE)をスキップ")
    args = ap.parse_args()

    OUT.mkdir(exist_ok=True)
    servers = config.SERVERS if args.server == "all" else [
        s for s in config.SERVERS if s.name == args.server
    ]
    kintone_cfg = next(s for s in config.SERVERS if s.name == "kintone_native")

    print("正解値（ground truth）を kintone から算出中...")
    try:
        truths = await compute_ground_truth()
        print(f"  truths = {truths}")
    except Exception as e:
        print(f"  ground truth 算出に失敗（採点は judge のみ）: {type(e).__name__}: {e}")
        truths = {}

    all_rows: list[RunMetrics] = []
    server_meta: dict = {}

    for server in servers:
        client = _client_for(server)
        try:
            async with client:
                if args.no_write:
                    rows, meta = await run_server(client, server, truths, None, False)
                else:
                    # 書き込み検証用の kintone セッション（テスト対象とは別接続）
                    async with open_session(kintone_cfg) as control:
                        rows, meta = await run_server(client, server, truths, control, True)
        except Exception as e:
            print(f"[{server.name}] 接続/実行に失敗: {type(e).__name__}: {e}")
            continue

        all_rows.extend(rows)
        server_meta[server.name] = meta

        # サーバー別の出力（コスト分離計測）
        sdir = OUT / server.name
        sdir.mkdir(exist_ok=True)
        write_csv(sdir / "raw.csv", [to_row(m) for m in rows])
        pt, ps = summarize(rows, {server.name: meta})
        write_csv(sdir / "summary_by_task.csv", pt)
        write_csv(sdir / "summary_by_server.csv", ps)
        actual = sum(m.cost_usd for m in rows)
        print(f"[{server.name}] 実コスト合計 = ${actual:.4f}（{len(rows)}ラン）")

    if not all_rows:
        print("計測結果なし。接続情報（.env / config.py）を確認してください。")
        return

    print("\n=== 統合出力 ===")
    write_csv(OUT / "raw.csv", [to_row(m) for m in all_rows])
    per_task, per_server = summarize(all_rows, server_meta)
    write_csv(OUT / "summary_by_task.csv", per_task)
    write_csv(OUT / "summary_by_server.csv", per_server)

    try:
        from .charts import make_charts
        make_charts(per_task, OUT)
    except Exception as e:
        print(f"  グラフ生成スキップ: {type(e).__name__}: {e}")

    print(f"\n結果ディレクトリ: {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
