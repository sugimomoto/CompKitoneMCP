"""書き込み（INSERT / UPDATE）ベンチマークタスク。

対象は活動履歴アプリ（WRITE_APP）。読み取りテストとは別アプリなので集計の正解値に影響しない。
各実行で一意の marker を「タイトル」に埋め込み、実行後に kintone 側（control セッション）で
そのレコードを検索して正誤を判定する。

タスク種別:
  - 単一 INSERT / UPDATE（1件）
  - 一括 INSERT / 条件一括 UPDATE（BULK_N=150件。kintoneの1回100件上限を超える）
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from .config import WRITE_APP

BULK_N = 150  # 一括タスクの件数（kintone の 1リクエスト100件上限を超える値）


def _text(result) -> str:
    return "\n".join(getattr(b, "text", "") for b in (getattr(result, "content", []) or []))


def _v(rec: dict, code: str):
    return (rec.get(code) or {}).get("value")


async def find_by_title(control, marker: str) -> list[dict]:
    """control（kintone MCP セッション）でタイトル完全一致レコードを検索する。"""
    d = json.loads(_text(await control.call_tool(
        "kintone-get-records",
        {"app": WRITE_APP, "limit": 500,
         "filters": {"textContains": [{"field": "タイトル", "value": marker}]}},
    )))
    return [r for r in d.get("records", []) if _v(r, "タイトル") == marker]


async def find_by_prefix(control, prefix: str) -> list[dict]:
    """タイトルが prefix で始まるレコードを検索する（一括タスクの件数照合用）。"""
    d = json.loads(_text(await control.call_tool(
        "kintone-get-records",
        {"app": WRITE_APP, "limit": 500,
         "filters": {"textContains": [{"field": "タイトル", "value": prefix}]}},
    )))
    return [r for r in d.get("records", []) if (_v(r, "タイトル") or "").startswith(prefix)]


async def create_marker_record(control, marker: str) -> None:
    """単一 UPDATE タスク用に、更新対象のレコードを1件作成する。"""
    await control.call_tool("kintone-add-records", {
        "app": WRITE_APP,
        "records": [{
            "タイトル": {"value": marker},
            "内容": {"value": "初期値"},
            "対応種別": {"value": "電話"},
            "対応日付": {"value": "2025-08-15"},
        }],
    })


async def create_bulk_marker_records(control, marker: str) -> None:
    """条件一括 UPDATE タスク用に、prefix 付きのレコードを BULK_N 件作成する（100件ずつ投入）。"""
    recs = [{
        "タイトル": {"value": f"{marker}-{i:03d}"},
        "内容": {"value": "初期値"},
        "対応種別": {"value": "電話"},
        "対応日付": {"value": "2025-08-15"},
    } for i in range(1, BULK_N + 1)]
    for s in range(0, len(recs), 100):
        await control.call_tool("kintone-add-records", {"app": WRITE_APP, "records": recs[s:s + 100]})


@dataclass
class WriteTask:
    id: str
    name: str
    category: str  # "insert" | "update" | "bulk_insert" | "bulk_update"
    make_prompt: Callable[[str], str]
    check: Callable[[object, str], Awaitable[bool]]
    setup: Optional[Callable[[object, str], Awaitable[None]]] = None
    # 一括タスクは出力が大きいので個別に上限を引き上げる
    max_tokens: Optional[int] = None
    max_iterations: Optional[int] = None


# ---- 単一 ----
async def _check_insert(control, marker: str) -> bool:
    recs = await find_by_title(control, marker)
    if not recs:
        return False
    r = recs[0]
    return _v(r, "対応種別") == "電話" and (_v(r, "対応日付") or "").startswith("2025-08-15")


async def _check_update(control, marker: str) -> bool:
    recs = await find_by_title(control, marker)
    return bool(recs) and _v(recs[0], "内容") == f"更新済み-{marker}"


# ---- 一括 ----
async def _check_bulk_insert(control, marker: str) -> bool:
    recs = await find_by_prefix(control, f"{marker}-")
    return len(recs) == BULK_N


async def _check_bulk_update(control, marker: str) -> bool:
    recs = await find_by_prefix(control, f"{marker}-")
    updated = sum(1 for r in recs if _v(r, "内容") == "更新済み")
    return updated == BULK_N


WRITE_TASKS: list[WriteTask] = [
    WriteTask(
        id="w1_insert",
        name="単一INSERT",
        category="insert",
        make_prompt=lambda m: (
            f"活動履歴アプリに新しいレコードを1件追加してください。"
            f"「タイトル」は「{m}」、「対応種別」は「電話」、"
            f"「対応日付」は「2025-08-15」、「内容」は「ベンチマーク登録テスト」に設定してください。"
        ),
        check=_check_insert,
    ),
    WriteTask(
        id="w2_update",
        name="単一UPDATE",
        category="update",
        make_prompt=lambda m: (
            f"活動履歴アプリで「タイトル」が「{m}」のレコードを1件特定し、"
            f"その「内容」を「更新済み-{m}」に変更してください。"
        ),
        check=_check_update,
        setup=create_marker_record,
    ),
    WriteTask(
        id="w3_bulk_insert",
        name=f"一括INSERT（{BULK_N}件）",
        category="bulk_insert",
        make_prompt=lambda m: (
            f"活動履歴アプリに、タイトルが「{m}-001」から「{m}-{BULK_N:03d}」までの連番になる "
            f"{BULK_N}件のレコードを追加してください。"
            f"1件ずつ追加するのではなく、できるだけ少ない回数で複数件をまとめて一括登録してください。"
            f"各レコードの「対応種別」は「電話」、"
            f"「対応日付」は「2025-08-15」、「内容」は「一括登録テスト」にしてください。"
        ),
        check=_check_bulk_insert,
        max_tokens=16000,
        max_iterations=40,
    ),
    WriteTask(
        id="w4_bulk_update",
        name=f"条件一括UPDATE（{BULK_N}件）",
        category="bulk_update",
        make_prompt=lambda m: (
            f"活動履歴アプリで、タイトルが「{m}-」で始まる{BULK_N}件のレコードすべてを対象に、"
            f"各レコードの「内容」を「更新済み」に変更してください。"
        ),
        check=_check_bulk_update,
        setup=create_bulk_marker_records,
        max_tokens=16000,
        max_iterations=40,
    ),
]
