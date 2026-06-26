"""書き込みベンチマークで作成したテストレコード（タイトルが BENCH- で始まる）を削除する。

  python -m scripts.cleanup_write_tasks            # ドライラン（件数のみ・削除なし）
  python -m scripts.cleanup_write_tasks --apply    # 実削除

対象は活動履歴アプリ（WRITE_APP）のみ。読み取りテスト用アプリには触れない。
"""
from __future__ import annotations

import argparse
import asyncio
import json

from benchmark.config import SERVERS, WRITE_APP
from benchmark.mcp_clients import open_session

PREFIX = "BENCH-"


def _text(result) -> str:
    return "\n".join(getattr(b, "text", "") for b in (getattr(result, "content", []) or []))


def _v(rec, code):
    return (rec.get(code) or {}).get("value")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="実際に削除する（無指定はドライラン）")
    args = ap.parse_args()

    server = next(s for s in SERVERS if s.name == "kintone_native")
    async with open_session(server) as session:
        # BENCH- を含むレコードを全件ページング取得し、タイトルが前方一致のものを対象に
        ids: list[str] = []
        offset = 0
        while True:
            d = json.loads(_text(await session.call_tool("kintone-get-records", {
                "app": WRITE_APP, "limit": 500, "offset": offset,
                "filters": {"textContains": [{"field": "タイトル", "value": PREFIX}]},
            })))
            recs = d.get("records", [])
            for r in recs:
                if (_v(r, "タイトル") or "").startswith(PREFIX):
                    rid = _v(r, "レコード番号") or _v(r, "$id")
                    if rid:
                        ids.append(str(rid))
            if len(recs) < 500:
                break
            offset += 500

        print(f"対象（タイトルが '{PREFIX}' で始まる）: {len(ids)} 件")
        if not args.apply:
            print("ドライランのため削除しません。実削除は --apply を付けてください。")
            return

        deleted = 0
        for s in range(0, len(ids), 100):
            chunk = ids[s:s + 100]
            await session.call_tool("kintone-delete-records", {"app": WRITE_APP, "ids": chunk})
            deleted += len(chunk)
            print(f"  削除 +{len(chunk)}（累計 {deleted}）")
        print(f"=== 削除完了: {deleted} 件")


if __name__ == "__main__":
    asyncio.run(main())
