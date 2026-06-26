"""計測結果のデータ構造とコスト計算。"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .config import PRICING


@dataclass
class RunMetrics:
    """1タスク×1サーバー×1試行の計測結果。"""

    server: str
    task_id: str
    repeat: int
    success: bool = False           # 例外なく完走したか
    correct: bool | None = None     # 正確性判定（None=自動判定なし）
    error: str = ""
    latency_s: float = 0.0
    tool_calls: int = 0             # tool_use ブロックの総数（ラウンドトリップ数）
    iterations: int = 0             # tool_runner のループ回数
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    final_text: str = ""

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )

    @property
    def cost_usd(self) -> float:
        return (
            self.input_tokens * PRICING["input"]
            + self.output_tokens * PRICING["output"]
            + self.cache_read_tokens * PRICING["cache_read"]
            + self.cache_write_tokens * PRICING["cache_write"]
        ) / 1_000_000


def to_row(m: RunMetrics) -> dict:
    """CSV 1行分の dict（派生値を含める。final_text は長いので冒頭のみ）。"""
    d = asdict(m)
    d["total_tokens"] = m.total_tokens
    d["cost_usd"] = round(m.cost_usd, 6)
    d["final_text"] = (m.final_text or "").replace("\n", " ")[:200]
    return d
