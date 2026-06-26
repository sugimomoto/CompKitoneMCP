"""ベンチマークタスク定義（実データに合わせてチューニング済み）。

検証は固定値ではなく、ground_truth.py が kintone から算出した正解値（truths）で行う。
各タスクは:
  - verify_fn(final_text, truths) -> bool : 数値の客観照合（主判定）
  - judge_fn(truths) -> str             : LLM-judge 用の合否基準（数値照合が落ちた時の保険）
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional


def _nums(text: str) -> set[int]:
    """文章中の整数を抽出（カンマ区切り対応）。"""
    out: set[int] = set()
    for m in re.findall(r"\d[\d,]*", text):
        try:
            out.add(int(m.replace(",", "")))
        except ValueError:
            pass
    return out


def count_equals(key: str) -> Callable[[str, dict], bool]:
    """truths[key] の数値が回答に含まれていれば正解。"""
    return lambda text, t: t.get(key) in _nums(text)


def all_values(key: str) -> Callable[[str, dict], bool]:
    """truths[key]（辞書）の全件数が回答に出現していれば正解。"""
    def f(text: str, t: dict) -> bool:
        vals = set((t.get(key) or {}).values())
        return bool(vals) and vals <= _nums(text)
    return f


@dataclass
class Task:
    id: str
    name: str
    category: str
    prompt: str
    verify_fn: Optional[Callable[[str, dict], bool]] = None
    judge_fn: Optional[Callable[[dict], str]] = None


TASKS: list[Task] = [
    Task(
        id="t1_fetch",
        name="単純取得",
        category="fetch",
        prompt="案件管理アプリから案件を5件取得し、案件名を一覧にしてください。",
        judge_fn=lambda t: "案件名が5件程度、リストや箇条書きで示されていれば合格。",
    ),
    Task(
        id="t2_won_count",
        name="条件フィルタ件数",
        category="filter",
        prompt="案件管理アプリで、商談フェーズが「受注」の案件は何件ありますか。件数を数値で明示してください。",
        verify_fn=count_equals("won_count"),
        judge_fn=lambda t: f"商談フェーズが「受注」の正しい件数は {t.get('won_count')} 件。これと一致すれば合格。",
    ),
    Task(
        id="t3_phase_counts",
        name="商談フェーズ別 件数集計",
        category="aggregate",
        prompt="案件管理アプリの全案件を商談フェーズごとに件数集計し、各フェーズの件数を示してください。",
        verify_fn=all_values("phase_counts"),
        judge_fn=lambda t: f"商談フェーズ別の正しい件数は {t.get('phase_counts')} 。各件数が概ね一致すれば合格。",
    ),
    Task(
        id="t4_dept_counts",
        name="部署別 件数集計",
        category="aggregate",
        prompt="担当者管理アプリの全担当者を部署ごとに件数集計し、各部署の件数を示してください。",
        verify_fn=all_values("dept_counts"),
        judge_fn=lambda t: f"部署別の正しい件数は {t.get('dept_counts')} 。各件数が概ね一致すれば合格。",
    ),
    Task(
        id="t5_date_phase",
        name="複合（期間×フェーズ）",
        category="complex",
        prompt=(
            "案件管理アプリで、受注予定日が2025年7月1日以降、"
            "かつ商談フェーズが「受注」の案件は何件ありますか。件数を数値で明示してください。"
        ),
        verify_fn=count_equals("h2_won_count"),
        judge_fn=lambda t: f"正しい件数は {t.get('h2_won_count')} 件。これと一致すれば合格。",
    ),
    Task(
        id="t6_total_sales",
        name="売上合計（SUM）",
        category="aggregate",
        prompt=(
            "案件管理アプリの全案件の「売上」の合計金額を計算してください。"
            "回答は円単位の整数値で、カンマや単位を付けずに示してください。"
        ),
        verify_fn=count_equals("total_sales"),
        judge_fn=lambda t: f"売上の正しい合計は {t.get('total_sales')} 円。これと一致すれば合格。",
    ),
]
