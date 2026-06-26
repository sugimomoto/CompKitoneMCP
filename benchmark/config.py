"""ベンチマークの設定。モデル・料金・繰り返し回数・各MCPサーバーの接続情報。

接続情報は環境変数（.env）から読み込む。.env.example をコピーして .env を作成すること。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

_REPO_ROOT = Path(__file__).resolve().parent.parent
# ローカル固定された公式 kintone MCP Server（npm: @kintone/mcp-server）
_KINTONE_BIN = _REPO_ROOT / "node_modules" / ".bin" / "kintone-mcp-server"

# ---- モデル / 実行条件（両サーバーで完全に統一する）----
MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 8000
# thinking 設定。比較のばらつきを抑えたい場合は {"type": "disabled"} か None に。
THINKING: dict | None = {"type": "adaptive"}
# 出力の深さ。low | medium | high | max
OUTPUT_CONFIG: dict | None = {"effort": "high"}

# 各タスクの繰り返し回数（レイテンシのばらつき対策。中央値を採用）
# 環境変数 BENCH_REPEATS で上書き可（コスト調整用）
REPEATS = int(os.environ.get("BENCH_REPEATS", "3"))
# tool_runner の最大ループ回数（暴走防止）
MAX_ITERATIONS = 15

# ---- 正確性判定 ----
USE_LLM_JUDGE = True
JUDGE_MODEL = "claude-sonnet-4-6"

# ---- 料金（USD / 100万トークン）。Sonnet 4.6 の単価 ----
PRICING = {
    "input": 3.0,
    "output": 15.0,
    "cache_read": 0.30,   # 約 0.1x
    "cache_write": 3.75,  # 約 1.25x（5分TTL）
}

# ---- プロンプトキャッシュ ----
# 公平な比較のため既定では cache_control を一切付けない（=キャッシュ無効）。
# 各リクエストが全額課金になり、サーバー間・タスク間で素直に比較できる。


@dataclass
class ServerConfig:
    name: str
    transport: str  # "stdio" | "http" | "sse"
    # stdio 用
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    # http / sse 用
    url: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    # コストをサーバー別に正確に計測するための Anthropic API キー（環境変数名）。
    # 未設定なら ANTHROPIC_API_KEY を使用。別キーにすると Anthropic 側の課金も分離できる。
    api_key_env: str | None = None


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _basic_auth_header(user: str, password: str) -> dict[str, str]:
    """ユーザーID:PAT を Base64 にした Basic 認証ヘッダ。両方揃った場合のみ付与。"""
    import base64

    if not (user and password):
        return {}
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


# 比較対象の2サーバー。どちらも同じ kintone データを参照する想定。
SERVERS: list[ServerConfig] = [
    # CData Connect AI MCP（クラウド/リモート）。kintone コネクタ経由で kintone を参照。
    # ローカル stdio 版を使う場合は kintone 側と同じく transport="stdio" に変更する。
    ServerConfig(
        name="cdata_connect_ai",
        transport="http",  # "sse" の場合もあり。エンドポイント仕様に合わせる。
        url=_env("CDATA_MCP_URL"),
        # CData Connect AI は ユーザーID + PAT を Basic 認証で渡す
        headers=_basic_auth_header(_env("CDATA_USERNAME"), _env("CDATA_PAT")),
        api_key_env="ANTHROPIC_API_KEY_CDATA",  # 未設定なら ANTHROPIC_API_KEY
    ),
    # 公式 kintone MCP Server（@kintone/mcp-server, ローカル stdio）。
    # 設定はコマンドライン引数ではなく環境変数で渡す（USERNAME/PASSWORD か API_TOKEN）。
    ServerConfig(
        name="kintone_native",
        transport="stdio",
        command=str(_KINTONE_BIN),
        args=[],
        env={
            "KINTONE_BASE_URL": _env("KINTONE_BASE_URL"),
            "KINTONE_USERNAME": _env("KINTONE_USERNAME"),
            "KINTONE_PASSWORD": _env("KINTONE_PASSWORD"),
            "KINTONE_API_TOKEN": _env("KINTONE_API_TOKEN"),
            # Basic認証（ベーシック認証セキュアアクセス等）
            "KINTONE_BASIC_AUTH_USERNAME": _env("KINTONE_BASIC_AUTH_USERNAME"),
            "KINTONE_BASIC_AUTH_PASSWORD": _env("KINTONE_BASIC_AUTH_PASSWORD"),
        },
        api_key_env="ANTHROPIC_API_KEY_KINTONE",  # 未設定なら ANTHROPIC_API_KEY
    ),
]

# 書き込み（INSERT/UPDATE）テスト対象アプリ。読み取りテスト（案件管理30/担当者管理31）とは
# 別アプリにして、集計の正解値に影響しないようにする。
WRITE_APP = "28"  # 活動履歴
