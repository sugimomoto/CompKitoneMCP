"""kintone の各アプリにダミーデータを投入する（ベンチマーク用に件数を増やす）。

  # ドライラン（生成内容を表示・書き込みなし）
  python -m scripts.seed_dummy_data --dry-run

  # 実投入（既定: 全4アプリに各1000件）
  python -m scripts.seed_dummy_data
  python -m scripts.seed_dummy_data --limit 1000 --apps 29,31,30,28

型に応じて値を生成する。USER_SELECT / ORGANIZATION_SELECT / GROUP_SELECT / FILE は
有効な実体（ユーザー・組織・ファイルキー）が必要なためスキップする。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
from datetime import date, timedelta

from benchmark.config import SERVERS
from benchmark.mcp_clients import open_session

APP_NAMES = {"28": "活動履歴", "29": "顧客管理", "30": "案件管理", "31": "担当者管理"}
DEFAULT_ORDER = ["29", "31", "30", "28"]  # 顧客→担当者→案件→活動履歴

# 設定不可 / 実体が必要でスキップする型
SKIP_TYPES = {
    "RECORD_NUMBER", "CREATED_TIME", "UPDATED_TIME", "CREATOR", "MODIFIER",
    "STATUS", "STATUS_ASSIGNEE", "CATEGORY", "CALC", "REFERENCE_TABLE",
    "GROUP", "SUBTABLE", "USER_SELECT", "ORGANIZATION_SELECT", "GROUP_SELECT",
    "FILE", "__ID__", "__REVISION__",
}

BATCH = 100  # kintone の一括登録上限

# ---- 値生成用のプール ----
_COMPANY_STEMS = [
    "山田", "佐藤", "鈴木", "高橋", "田中", "渡辺", "伊藤", "中村", "小林", "加藤",
    "吉田", "山本", "松本", "井上", "木村", "林", "斎藤", "清水", "山口", "森",
    "池田", "橋本", "阿部", "石川", "前田", "藤田", "後藤", "近藤", "村上", "遠藤",
]
_COMPANY_SUFFIX = ["商事", "工業", "製作所", "物産", "システムズ", "建設", "電機", "食品", "運輸", "ホールディングス"]
_COMPANY_KIND = ["株式会社", "有限会社", "合同会社"]
_LAST = ["佐藤", "鈴木", "高橋", "田中", "伊藤", "渡辺", "山本", "中村", "小林", "加藤"]
_FIRST = ["太郎", "花子", "一郎", "美咲", "健太", "由美", "翔太", "彩", "大輔", "結衣"]
_KANA_LAST = ["サトウ", "スズキ", "タカハシ", "タナカ", "イトウ", "ワタナベ", "ヤマモト", "ナカムラ", "コバヤシ", "カトウ"]
_KANA_FIRST = ["タロウ", "ハナコ", "イチロウ", "ミサキ", "ケンタ", "ユミ", "ショウタ", "アヤ", "ダイスケ", "ユイ"]
_DEPT = ["営業1部", "営業2部", "営業3部", "マーケティング部", "カスタマーサクセス部", "技術部", "管理部", "経営企画部"]
_TITLE = ["代表取締役", "部長", "課長", "係長", "主任", "担当", "その他"]

# 会社名プール（複数レコードで重複させ、集計に厚みを出す）
_COMPANIES = [
    f"{random.choice(_COMPANY_STEMS)}{random.choice(_COMPANY_SUFFIX)}{random.choice(_COMPANY_KIND)}"
    for _ in range(80)
]

_DATE_START = date(2024, 1, 1)
_DATE_END = date(2025, 12, 31)


def _rand_date() -> str:
    span = (_DATE_END - _DATE_START).days
    return (_DATE_START + timedelta(days=random.randint(0, span))).isoformat()


def _phone() -> str:
    return f"0{random.randint(3,9)}-{random.randint(1000,9999)}-{random.randint(1000,9999)}"


def _gen_text(code: str, ftype: str, company: str, idx: int) -> str:
    c = code
    if "会社名" in c or "顧客名" in c:
        return company
    if c == "案件名":
        return f"{company} 案件{idx}"
    if c in ("姓",) :
        return random.choice(_LAST)
    if c in ("名",):
        return random.choice(_FIRST)
    if c in ("お名前",):
        return f"{random.choice(_LAST)} {random.choice(_FIRST)}"
    if c == "姓_フリガナ":
        return random.choice(_KANA_LAST)
    if c == "名_フリガナ":
        return random.choice(_KANA_FIRST)
    if c == "お名前_フリガナ":
        return f"{random.choice(_KANA_LAST)} {random.choice(_KANA_FIRST)}"
    if c == "部署":
        return random.choice(_DEPT)
    if c == "役職":
        return random.choice(_TITLE)
    if c == "郵便番号":
        return f"{random.randint(100,999)}-{random.randint(1000,9999)}"
    if c == "住所" or c == "建物名":
        return f"テスト町{random.randint(1,9)}-{random.randint(1,20)}-{random.randint(1,20)}"
    if c == "タイトル":
        return f"{company} への対応{idx}"
    if ftype == "MULTI_LINE_TEXT":
        return f"ダミーデータ（自動生成）レコード{idx} / {company}"
    if ftype == "LINK":
        if "メール" in c:
            return f"user{idx}@example.com"
        if "Web" in c:
            return f"https://example.com/{idx}"
        return _phone()
    return f"{c}-{idx}"


def _gen_value(code: str, field: dict, company: str, idx: int, fk_max: int, lookups: dict):
    t = field.get("type")
    if t in SKIP_TYPES:
        return None
    # ルックアップ項目は参照先の実在値からのみ設定（候補が無ければ空のままスキップ）
    if code in lookups:
        pool = lookups[code]
        return {"value": random.choice(pool)} if pool else None
    if t in ("DROP_DOWN", "RADIO_BUTTON"):
        opts = list((field.get("options") or {}).keys())
        return {"value": random.choice(opts)} if opts else None
    if t == "NUMBER":
        if code == "売上":
            return {"value": str(random.randint(10, 1000) * 10000)}
        if "No" in code:  # 顧客No / 案件No 等の参照番号
            return {"value": str(random.randint(1, fk_max))}
        return {"value": str(random.randint(1, 1000))}
    if t in ("DATE", "DATETIME", "TIME"):
        return {"value": _rand_date()}
    if t in ("SINGLE_LINE_TEXT", "MULTI_LINE_TEXT", "RICH_TEXT", "LINK"):
        val = _gen_text(code, t, company, idx)
        # UNIQUE 制約のある項目は連番を付与して一意化（例: 顧客管理の会社名）
        if field.get("unique") and str(idx) not in val:
            val = f"{val}{idx}"
        return {"value": val}
    return None  # 未対応型はスキップ


def build_records(props: dict, n: int, fk_max: int, lookups: dict) -> list[dict]:
    records = []
    for i in range(1, n + 1):
        company = random.choice(_COMPANIES)
        rec = {}
        for code, field in props.items():
            v = _gen_value(code, field, company, i, fk_max, lookups)
            if v is not None:
                rec[code] = v
        records.append(rec)
    return records


def _text(result) -> str:
    return "\n".join(getattr(b, "text", "") for b in (getattr(result, "content", []) or []))


async def _fetch_pool(session, app_id: str, key_field: str) -> list[str]:
    """ルックアップ参照先アプリから key_field の実在値を集めてプール化する。"""
    data = json.loads(_text(await session.call_tool("kintone-get-records", {"app": app_id})))
    vals = {(r.get(key_field) or {}).get("value") for r in data.get("records", [])}
    return [v for v in vals if v]


async def seed(session, app_id: str, n: int, dry_run: bool) -> None:
    name = APP_NAMES.get(app_id, app_id)
    fields = json.loads(_text(await session.call_tool("kintone-get-form-fields", {"app": app_id})))
    props = fields.get("properties", {})

    # ルックアップ項目（参照先の実在値からのみ設定可能）。実投入時のみ候補を取得。
    lookups: dict = {}
    if not dry_run:
        for code, f in props.items():
            lk = f.get("lookup")
            if not lk:
                continue
            ra = (lk.get("relatedApp") or {}).get("app")
            rk = lk.get("relatedKeyField")
            if ra and rk:
                pool = await _fetch_pool(session, ra, rk)
                lookups[code] = pool
                print(f"  ルックアップ {code} ← app{ra}.{rk}: 候補 {len(pool)} 件")

    settable = [c for c, f in props.items()
                if _gen_value(c, f, "x", 1, n, lookups) is not None]
    print(f"\n=== {name}(app={app_id}) 設定対象フィールド({len(settable)}): {settable}")

    records = build_records(props, n, n, lookups)

    if dry_run:
        print(f"--- ドライラン: 生成サンプル2件（書き込みなし）---")
        for r in records[:2]:
            print(json.dumps(r, ensure_ascii=False))
        print(f"（合計 {len(records)} 件を生成。実投入時は {((n + BATCH - 1)//BATCH)} バッチ）")
        return

    added = 0
    for start in range(0, len(records), BATCH):
        chunk = records[start:start + BATCH]
        result = await session.call_tool("kintone-add-records", {"app": app_id, "records": chunk})
        if getattr(result, "isError", False):
            print(f"  バッチ{start//BATCH} 失敗: {_text(result)[:300]}")
            raise SystemExit(f"{name} で投入失敗。中断します。")
        try:
            ids = json.loads(_text(result)).get("ids", [])
            added += len(ids)
        except Exception:
            added += len(chunk)
        print(f"  バッチ{start//BATCH + 1}: +{len(chunk)} (累計 {added})")
    print(f"=== {name}: {added} 件 投入完了")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=1000, help="各アプリの投入件数")
    ap.add_argument("--apps", default=",".join(DEFAULT_ORDER), help="対象アプリID（カンマ区切り）")
    ap.add_argument("--dry-run", action="store_true", help="生成内容を表示するだけで投入しない")
    args = ap.parse_args()

    app_ids = [a.strip() for a in args.apps.split(",") if a.strip()]
    server = next(s for s in SERVERS if s.name == "kintone_native")

    async with open_session(server) as session:
        for app_id in app_ids:
            await seed(session, app_id, args.limit, args.dry_run)

    if args.dry_run:
        print("\nドライラン完了。問題なければ --dry-run を外して実行してください。")


if __name__ == "__main__":
    asyncio.run(main())
