"""ベンチマークの正解値（グランドトゥルース）を kintone から動的に算出する。

CData / kintone のどちらの回答も、この「kintone 実データから計算した正解」で採点する。
全件をページング取得して集計するため、データが増減しても常に正しい期待値になる。
"""
from __future__ import annotations

import json
from collections import Counter

from .config import SERVERS
from .mcp_clients import open_session

DEALS_APP = "30"     # 案件管理
CONTACTS_APP = "31"  # 担当者管理


def _text(result) -> str:
    return "\n".join(getattr(b, "text", "") for b in (getattr(result, "content", []) or []))


def _v(rec: dict, code: str):
    return (rec.get(code) or {}).get("value")


async def _fetch_all(session, app_id: str, page: int = 500) -> list[dict]:
    """get-records をページングして全件取得する。"""
    out: list[dict] = []
    offset = 0
    while True:
        d = json.loads(_text(await session.call_tool(
            "kintone-get-records", {"app": app_id, "limit": page, "offset": offset}
        )))
        recs = d.get("records", [])
        out.extend(recs)
        if len(recs) < page:
            break
        offset += page
        if offset > 20000:  # 安全弁
            break
    return out


async def compute_ground_truth() -> dict:
    """タスクの採点に使う正解値をまとめて算出する。"""
    server = next(s for s in SERVERS if s.name == "kintone_native")
    async with open_session(server) as session:
        deals = await _fetch_all(session, DEALS_APP)
        contacts = await _fetch_all(session, CONTACTS_APP)

    phase = Counter(_v(r, "商談フェーズ") for r in deals)
    product = Counter(_v(r, "提案商品") for r in deals)
    total_sales = sum(int(float(_v(r, "売上") or 0)) for r in deals)
    h2_won = sum(
        1 for r in deals
        if (_v(r, "受注予定日") or "") >= "2025-07-01" and _v(r, "商談フェーズ") == "受注"
    )
    dept = Counter(_v(r, "部署") for r in contacts)

    return {
        "deal_total": len(deals),
        "phase_counts": {k: v for k, v in phase.items() if k},
        "won_count": phase.get("受注", 0),
        "product_counts": {k: v for k, v in product.items() if k},
        "total_sales": total_sales,
        "h2_won_count": h2_won,
        "contact_total": len(contacts),
        "dept_counts": {k: v for k, v in dept.items() if k},
    }
