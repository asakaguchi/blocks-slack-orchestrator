# Cloud Run Bot Service 仕様

## 1. 概要
Slack からのリクエストを受け、Vertex AI と MCP サーバーを仲介するバックエンド。Python (FastAPI) を想定するが、他言語でも同等機能を実装可能。

## 2. エンドポイント定義
| メソッド | パス | 用途 |
|----------|------|------|
| POST | `/slack/events` | Slack Events API からのリクエスト受付 |
| POST | `/slack/commands` | Slash コマンド（必要時） |
| GET  | `/health` | 健全性チェック |
| GET  | `/ready` (任意) | Cloud Run 健全性チェック用の軽量エンドポイント |

### `/slack/events`
- **処理フロー**
  1. Slack 署名（`X-Slack-Signature`, `X-Slack-Request-Timestamp`）検証
  2. URL Verification (`challenge`) 対応
  3. `event.type` が `app_mention` の場合、本文を解析してメイン処理へ
  4. 即時 200 応答（※本処理は非同期キューへ投入可）
  5. 背景処理ではイベントごとにワークフロークラスをインスタンス化し、状態の共有を避ける

## 3. Vertex AI 呼び出し仕様
- **前段モデル呼び出し**
  - 入力: ユーザーの質問、利用可能ツール一覧、会話コンテキスト
  - 出力: JSON (例)
    ```json
    {
      "tool_calls": [
        {
          "tool": "search_blocks",
          "arguments": {"query": "BigQuery", "category": null}
        }
      ],
      "follow_up": null
    }
    ```
  - 検証: `tool` 名が許可リスト内か、`arguments` が schema に従うか
  - 検証失敗時は MCP を呼び出さず、フォールバックメッセージを Slack に返す
  - LLM が不要な引数キーを含めた場合はエラー扱いとし、ユーザーへ再入力を促す

- **後段モデル呼び出し**
  - 入力: MCP からのレスポンス（整形済み JSON）＋ユーザー質問＋追加指示（Slack 用書式など）
  - 出力: Slack へ投稿するメッセージ。Markdown ベース推奨。
  - MCP レスポンスがエラーを含む場合は、そのエラー要約を `context` に含めた上で後段 LLM に渡し、ユーザーに状況を説明させる

## 4. MCP 呼び出し仕様

### プロトコル
MCP サーバーは **JSON-RPC 2.0 over Server-Sent Events (SSE)** で動作します。

### エンドポイント
すべてのリクエストは `POST /mcp/`（または `/mcp`）に送信します。
- `/mcp/initialize` や `/mcp/call_tool` などの個別パスは存在しません
- JSON-RPC の `method` フィールドで操作を指定します

### 必須ヘッダー
```
Content-Type: application/json
Accept: application/json, text/event-stream
Authorization: Bearer <token>（オプション、MCP_BEARER_TOKENが設定されている場合）
```
- `Accept` ヘッダーには **両方** の値が必要です（どちらか一方だけだと 406 Not Acceptable）
- 初回リクエスト以降は `mcp-session-id: <session_id>` ヘッダーが必須

### セッション初期化
```json
POST /mcp/
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "initialize",
  "params": {
    "protocolVersion": "2024-11-05",
    "capabilities": {},
    "clientInfo": {
      "name": "slack-bot-mcp-client",
      "version": "1.0.0"
    }
  }
}
```
レスポンスヘッダー `mcp-session-id` からセッションIDを取得します。

### 初期化完了通知
FastMCPサーバーは初期化後に `notifications/initialized` 通知を要求します:
```json
POST /mcp/message
Headers: mcp-session-id: <session_id>
{
  "jsonrpc": "2.0",
  "method": "notifications/initialized"
}
```
この通知を送信するまで、他のリクエストは受け付けられません。

### ツール呼び出し
```json
POST /mcp/message
Headers: mcp-session-id: <session_id>
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/call",
  "params": {
    "name": "search_blocks",
    "arguments": {
      "query": "BigQuery",
      "category": null
    }
  }
}
```

### レスポンス形式
SSE ストリームで JSON-RPC レスポンスが返されます：
```
data: {"jsonrpc":"2.0","id":1,"result":{...}}
```
または
```
data: {"jsonrpc":"2.0","id":1,"error":{"code":-32600,"message":"..."}}
```


FastMCPは `tools/call` のレスポンスを以下の形式でラップします:
```json
{
  "content": [
    {
      "type": "text",
      "text": "{\"results\": [...実際のデータ...]}"
    }
  ],
  "isError": false
}
```
クライアント側では `content[0].text` からJSON文字列をパースし、`results` フィールドを抽出する必要があります。

### ツールアクセス制御
| ツール名 | 用途 | 主パラメータ |
|----------|------|---------------|
| `search_blocks` | キーワード検索 | `query`, `category?` |
| `get_block_details` | 詳細取得 | `identifier` |
| `list_blocks_in_category` | カテゴリ別リスト | `category` |
| `list_categories` | カテゴリ一覧 | なし |

## 5. エラー処理
- Slack への再通知用に、失敗時メッセージテンプレートを用意
- Vertex AI 呼び出し失敗: リトライ（最大 2 回）後に簡易回答（「現在回答できません」）
- MCP 呼び出し失敗: セッション再初期化後の再実行、または LLM へエラーデータを渡して説明文生成
  - MCP セッション初期化が連続で失敗した場合は「内部で問題が発生した」旨の明示的なメッセージを返信する
  - Slack 投稿失敗時は AsyncWebClient のリトライ機構かアプリ側でリトライを行い、最終的に管理者へ通知

## 6. ログ設計
- Cloud Logging へ JSON 形式で出力
- 主なフィールド: `event=slack_request`, `event=llm_call`, `event=mcp_call`, `status`, `duration_ms`
- エラー時は `error_type`, `retry_count`, `session_id` を付加

## 7. セキュリティ
- Slack 署名検証必須
- MCP 認証トークンを Secret Manager から取得し、ヘッダーに注入
- Cloud Run の実行サービスアカウントには `roles/secretmanager.secretAccessor`, `roles/aiplatform.user` など必要最小限のロールを付与
- Vertex AI 呼び出しは ADC（Application Default Credentials）を前提とし、鍵ファイルは使用しない

## 8. デプロイ設定 (推奨)
- `min-instances=1`
- `max-instances` はトラフィックに応じて設定
- `timeout=60s`
- 環境変数例:
  - `SLACK_SIGNING_SECRET`
  - `SLACK_BOT_TOKEN`
  - `MCP_ENDPOINT`
  - `MCP_BEARER_TOKEN`
  - `VERTEX_PROJECT`
  - `VERTEX_LOCATION`
  - `VERTEX_MODEL_ID_FRONT`
  - `VERTEX_MODEL_ID_BACK`
  - Cloud Run が注入する `PORT` を使用してリッスン（アプリ内でハードコード禁止）
  - 同一コンテナ内での並列処理を考慮し、各リクエストで MCP セッションと LLM 呼び出しクライアントを分離する

## 9. Python 実装スケッチ
```python
from fastapi import FastAPI, Request

app = FastAPI()

@app.post("/slack/events")
async def handle_events(req: Request):
    verify_slack_signature(req)
    payload = await req.json()
    if payload.get("type") == "url_verification":
        return payload["challenge"]

    event = payload.get("event", {})
    if event.get("type") == "app_mention":
        enqueue_main_flow(event)
    return {"ok": True}
```

## 10. 未解決事項
- 会話履歴の永続化有無（Firestore 等）
- Vertex AI モデルの最終選定と費用見積り
- マルチワークスペース対応の必要性
- Slack Block Kit でのリッチレスポンス標準化
