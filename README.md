# CData Connect AI MCP vs kintone MCP ベンチマーク

同一の kintone データに対して、**CData Connect AI MCP**（kintone コネクタ経由）と
**ネイティブ kintone MCP**（ローカル stdio）を Claude API 経由で動かし、
トークン数・コスト・ツール呼び出し回数・レイテンシ・成功率を比較する。

両サーバーとも Anthropic SDK の `tool_runner` + `async_mcp_tool` で動かすため、
**まったく同じループ・同じ計測コード**で揃えて測れる。

## 計測する指標

| 指標 | 取得方法 |
|---|---|
| ツール定義オーバーヘッド | `count_tokens` を tools あり/なしで差分（サーバーごとに1回） |
| input/output トークン | `tool_runner` 各 `BetaMessage.usage` を累積 |
| キャッシュトークン | `usage.cache_read_input_tokens` / `cache_creation_input_tokens` |
| ツール呼び出し回数 | 全メッセージ中の `tool_use` ブロック数 |
| レイテンシ | タスク開始〜完了の実時間 |
| 正確性 | kintone から**動的算出した正解値**で数値照合（[ground_truth.py](benchmark/ground_truth.py)）＋ LLM-judge 保険 |
| コスト | トークン × 単価 |

## ベンチマークタスク（[tasks.py](benchmark/tasks.py)）

実データ（案件管理1016件・担当者管理1008件）に対して同一プロンプトを両サーバーへ投げる:

| ID | 内容 | 検証 |
|---|---|---|
| t1 | 案件を5件取得し案件名一覧 | LLM-judge |
| t2 | 商談フェーズ=受注 の件数 | 件数一致 |
| t3 | 商談フェーズ別 件数集計（6フェーズ） | 全件数一致 |
| t4 | 部署別 件数集計（担当者管理） | 全件数一致 |
| t5 | 受注予定日2025下半期 かつ 受注 の件数 | 件数一致 |
| t6 | 全案件の売上合計（SUM） | 合計一致 |

集計系（t3/t4/t6）は kintone MCP では `get-records`（最大500件/回）の**ページング＋クライアント集計**が必要なのに対し、CData は SQL の `GROUP BY`/`SUM` で完結するため、ツール呼び出し回数・トークンの差が出やすい。

> 公平性のため、既定では **プロンプトキャッシュを使わない**（`cache_control` を付けない）。
> 各リクエストが全額課金になり、サーバー間・タスク間で素直に比較できる。

## セットアップ

```bash
# Python 依存
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# kintone MCP（公式 @kintone/mcp-server）はローカル固定済み。未取得なら:
npm install

cp .env.example .env   # 値を埋める
```

### 設定が必要な箇所

1. **`.env`**
   - `ANTHROPIC_API_KEY`
   - CData: `CDATA_MCP_URL` ＋ `CDATA_USERNAME`/`CDATA_PAT`（ユーザーID:PAT を Basic 認証で送信）
   - kintone: `KINTONE_BASE_URL` ＋ `KINTONE_USERNAME`/`KINTONE_PASSWORD`（または `KINTONE_API_TOKEN`）。
     ベーシック認証セキュアアクセスは `KINTONE_BASIC_AUTH_USERNAME`/`KINTONE_BASIC_AUTH_PASSWORD`
2. **`benchmark/config.py`**
   - kintone は `@kintone/mcp-server`（ローカル stdio）に設定済み。変更不要。
   - CData Connect AI MCP が SSE エンドポイントなら `transport="sse"` に変更。
     ローカル stdio 版を使うなら kintone 側と同じ stdio 形式に変更。
3. **`benchmark/tasks.py`**
   - アプリ名・フィールド名（「案件管理アプリ」「担当部署」等）を実環境に合わせる。

## 疎通確認

接続情報を埋めたら、まず各サーバーにつながるか確認する:

```bash
python -m scripts.check_connection
```

各サーバーのツール一覧と件数を表示し、`ANTHROPIC_API_KEY` があればツール定義の
トークンオーバーヘッドも実測する。

## 実行

```bash
python -m benchmark.main
```

## 補助スクリプト

```bash
# 各サーバーの疎通＋ツール一覧（+APIキーがあればツール定義トークン）
python -m scripts.check_connection

# kintone の登録アプリ・フィールドを確認
python -m scripts.inspect_kintone

# ダミーデータ投入（各アプリ1000件）。--dry-run で生成内容のみ確認
python -m scripts.seed_dummy_data --dry-run
python -m scripts.seed_dummy_data --limit 1000
```

`results/` に出力される:
- `raw.csv` … 全試行の生データ
- `summary_by_task.csv` … (サーバー×タスク) ごとの中央値・成功率・正確率
- `summary_by_server.csv` … サーバー全体の集計（ツール数・定義オーバーヘッド含む）
- `chart_*.png` … タスク別グループ棒グラフ（トークン/呼び出し回数/レイテンシ/コスト）

## 公平性の前提（揃えてある条件）

- 同一モデル `claude-opus-4-8`、同一 `max_tokens`、同一 `thinking`/`effort`
- 同じ自然言語プロンプトを両サーバーに投げる
- 各タスクは新規会話で独立実行、各タスク `REPEATS` 回繰り返して中央値
- 両サーバーとも全ツールロード（`tool_search` は使わない）

## 注意

- `tool_runner` / `async_mcp_tool` は Anthropic SDK のベータ機能。SDK は最新を推奨。
- LLM-judge（`config.USE_LLM_JUDGE`）の採点トークンは計測対象に含めない（別計上）。
