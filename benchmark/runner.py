"""タスク実行ロジック。tool_runner でツールループを回し、全メトリクスを収集する。"""
from __future__ import annotations

import time
import uuid
from typing import Any

import anthropic

from . import config
from .metrics import RunMetrics
from .tasks import Task
from .write_tasks import WriteTask


def _extract_text(message: Any) -> str:
    return "\n".join(
        b.text for b in message.content if getattr(b, "type", None) == "text"
    ).strip()


def _count_tool_uses(message: Any) -> int:
    return sum(1 for b in message.content if getattr(b, "type", None) == "tool_use")


async def measure_tool_overhead(
    client: anthropic.AsyncAnthropic, tool_schemas: list[dict]
) -> int:
    """ツール定義がコンテキストに載せるトークン数 = (toolsあり) - (toolsなし)。

    count_tokens を使うため推定（tiktoken等）ではなく実値。サーバーごとに1回だけ測る。
    """
    base = await client.messages.count_tokens(
        model=config.MODEL,
        messages=[{"role": "user", "content": "x"}],
    )
    with_tools = await client.messages.count_tokens(
        model=config.MODEL,
        messages=[{"role": "user", "content": "x"}],
        tools=tool_schemas,
    )
    return with_tools.input_tokens - base.input_tokens


async def _run_prompt(
    client: anthropic.AsyncAnthropic,
    runner_tools: list,
    server_name: str,
    task_id: str,
    prompt: str,
    repeat: int,
    max_tokens: int | None = None,
    max_iterations: int | None = None,
) -> RunMetrics:
    """プロンプトを tool_runner で実行し、累積トークン・呼び出し回数・レイテンシを計測する。"""
    m = RunMetrics(server=server_name, task_id=task_id, repeat=repeat)
    iter_cap = max_iterations or config.MAX_ITERATIONS

    runner_kwargs: dict[str, Any] = dict(
        model=config.MODEL,
        max_tokens=max_tokens or config.MAX_TOKENS,
        messages=[{"role": "user", "content": prompt}],
        tools=runner_tools,
    )
    if config.THINKING is not None:
        runner_kwargs["thinking"] = config.THINKING
    if config.OUTPUT_CONFIG is not None:
        runner_kwargs["output_config"] = config.OUTPUT_CONFIG

    start = time.monotonic()
    final_text = ""
    iterations = 0
    try:
        runner = client.beta.messages.tool_runner(**runner_kwargs)
        async for message in runner:
            iterations += 1
            u = message.usage
            m.input_tokens += getattr(u, "input_tokens", 0) or 0
            m.output_tokens += getattr(u, "output_tokens", 0) or 0
            m.cache_read_tokens += getattr(u, "cache_read_input_tokens", 0) or 0
            m.cache_write_tokens += getattr(u, "cache_creation_input_tokens", 0) or 0
            m.tool_calls += _count_tool_uses(message)
            text = _extract_text(message)
            if text:
                final_text = text  # 最後の text ブロックが最終回答
            if iterations >= iter_cap:
                break
        m.success = True
    except anthropic.APIStatusError as e:
        m.error = f"{type(e).__name__}: {e.status_code} {e.message}"
    except anthropic.APIConnectionError as e:
        m.error = f"APIConnectionError: {e}"
    except Exception as e:  # MCP 側の失敗など
        m.error = f"{type(e).__name__}: {e}"

    m.latency_s = round(time.monotonic() - start, 3)
    m.iterations = iterations
    m.final_text = final_text
    return m


async def run_task(
    client: anthropic.AsyncAnthropic,
    runner_tools: list,
    server_name: str,
    task: Task,
    repeat: int,
) -> RunMetrics:
    """読み取りタスクを実行する。"""
    return await _run_prompt(client, runner_tools, server_name, task.id, task.prompt, repeat)


async def run_write_task(
    client: anthropic.AsyncAnthropic,
    runner_tools: list,
    control,
    server_name: str,
    wtask: WriteTask,
    repeat: int,
) -> RunMetrics:
    """書き込みタスク（INSERT/UPDATE）を実行し、kintone 側で結果を検証する。

    control は検証用の kintone MCP セッション（テスト対象サーバーとは別接続）。
    """
    marker = f"BENCH-{server_name}-{wtask.id}-{repeat}-{uuid.uuid4().hex[:6]}"
    try:
        if wtask.setup is not None:
            await wtask.setup(control, marker)
    except Exception as e:
        m = RunMetrics(server=server_name, task_id=wtask.id, repeat=repeat)
        m.error = f"setup失敗: {type(e).__name__}: {e}"
        return m

    m = await _run_prompt(
        client, runner_tools, server_name, wtask.id, wtask.make_prompt(marker), repeat,
        max_tokens=wtask.max_tokens, max_iterations=wtask.max_iterations,
    )

    # 実行後に kintone 側で実データを確認して正誤判定
    try:
        m.correct = await wtask.check(control, marker)
    except Exception:
        m.correct = None
    return m


async def verify(
    client: anthropic.AsyncAnthropic, task: Task, final_text: str, truths: dict
) -> bool | None:
    """正確性判定。

    1) verify_fn による数値の客観照合（主判定）
    2) 数値照合が落ちた場合は judge_fn の基準で LLM-judge（表記ゆれの保険）
    truths が無い等で判定不能なら None。
    """
    if not final_text:
        return False
    try:
        if task.verify_fn is not None:
            if task.verify_fn(final_text, truths):
                return True
            if config.USE_LLM_JUDGE and task.judge_fn is not None:
                return await _llm_judge(client, task.prompt, task.judge_fn(truths), final_text)
            return False
        if config.USE_LLM_JUDGE and task.judge_fn is not None:
            return await _llm_judge(client, task.prompt, task.judge_fn(truths), final_text)
    except Exception:
        return None
    return None


async def _llm_judge(
    client: anthropic.AsyncAnthropic, prompt: str, criteria: str, final_text: str
) -> bool:
    resp = await client.messages.create(
        model=config.JUDGE_MODEL,
        max_tokens=10,
        messages=[
            {
                "role": "user",
                "content": (
                    "あなたは採点者です。合否基準に照らして回答が合格か判定し、"
                    "PASS か FAIL の1単語だけで答えてください。\n\n"
                    f"【タスク】{prompt}\n"
                    f"【合否基準】{criteria}\n"
                    f"【回答】{final_text}"
                ),
            }
        ],
    )
    text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text").upper()
    return "PASS" in text
