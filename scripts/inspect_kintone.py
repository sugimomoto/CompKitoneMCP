"""kintone に登録済みのアプリとフィールドを MCP 経由で確認する。

  python -m scripts.inspect_kintone

タスク（benchmark/tasks.py）を実アプリ名・実フィールド名に合わせてチューニングするための調査用。
"""
from __future__ import annotations

import asyncio
import json

from benchmark.config import SERVERS
from benchmark.mcp_clients import open_session


def _text(result) -> str:
    """call_tool の結果から text を連結して取り出す。"""
    parts = []
    for block in getattr(result, "content", []) or []:
        t = getattr(block, "text", None)
        if t:
            parts.append(t)
    return "\n".join(parts)


def _schema_of(session_tools, name: str):
    for t in session_tools:
        if t.name == name:
            return t.inputSchema
    return None


async def main() -> None:
    server = next(s for s in SERVERS if s.name == "kintone_native")
    async with open_session(server) as session:
        tools = (await session.list_tools()).tools

        # 参考: 主要ツールの入力スキーマ
        for name in ("kintone-get-apps", "kintone-get-form-fields", "kintone-get-records"):
            print(f"\n### inputSchema: {name}")
            print(json.dumps(_schema_of(tools, name), ensure_ascii=False, indent=2))

        # アプリ一覧
        print("\n=== kintone-get-apps ===")
        apps_result = await session.call_tool("kintone-get-apps", {})
        apps_text = _text(apps_result)
        print(apps_text[:4000])

        # JSON を解釈してアプリIDを拾い、各アプリのフィールドを取得
        try:
            data = json.loads(apps_text)
        except Exception:
            print("\n(アプリ一覧のJSON解釈に失敗。上の生出力を参照してください)")
            return

        apps = data.get("apps", data) if isinstance(data, dict) else data
        if not isinstance(apps, list):
            print("\n(アプリ配列を特定できませんでした)")
            return

        for app in apps:
            app_id = app.get("appId") or app.get("app") or app.get("id")
            app_name = app.get("name") or app.get("appName")
            print(f"\n=== フィールド: app={app_id} name={app_name} ===")
            try:
                # get-form-fields の引数名はスキーマに合わせて app / appId を両対応
                for arg in ({"app": app_id}, {"appId": app_id}):
                    fields_result = await session.call_tool("kintone-get-form-fields", arg)
                    txt = _text(fields_result)
                    if txt and "error" not in txt.lower()[:50]:
                        print(txt[:3000])
                        break
            except Exception as e:
                print(f"  取得失敗: {type(e).__name__}: {e}")


if __name__ == "__main__":
    asyncio.run(main())
