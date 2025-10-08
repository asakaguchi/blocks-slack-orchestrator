# Slack連携MCPアシスタント Backend

Slack ワークスペースでの自然言語問い合わせに対し、MCP サーバー（blocks-reference-mcp）から得た情報を元に回答する自動応答システムです。

## アーキテクチャ

```
Slack App → Cloud Run Bot Service → Vertex AI LLM (前段)
                                  ↘ MCP Server (blocks-reference-mcp)
                                   ↘ Vertex AI LLM (後段)
```

## 技術スタック

- **言語**: Python 3.12+
- **フレームワーク**: FastAPI
- **LLM**: Vertex AI (Gemini)
- **デプロイ**: Google Cloud Run
- **認証**: ADC (Application Default Credentials)
- **パッケージ管理**: uv

## プロジェクト構成

```
backend/
├── src/
│   ├── main.py              # FastAPIアプリケーション
│   ├── config.py            # 環境変数・設定管理
│   ├── slack/
│   │   ├── verification.py  # Slack署名検証
│   │   └── client.py        # Slackクライアント
│   ├── vertex_ai/
│   │   ├── client.py        # Vertex AI LLM呼び出し
│   │   └── prompts.py       # プロンプトテンプレート
│   ├── mcp/
│   │   └── client.py        # MCPクライアント
│   ├── workflows/
│   │   └── bot_flow.py      # メインワークフロー
│   └── utils/
│       └── logging.py       # ログ設定
├── pyproject.toml           # Python依存関係
├── Dockerfile               # Dockerイメージ定義
├── cloudbuild.yaml          # Cloud Build設定
├── deploy.sh                # デプロイスクリプト
└── .env.example             # 環境変数サンプル
```

## セットアップ

### 1. 環境変数設定

`.env.example` をコピーして `.env` を作成し、必要な値を設定します。

```bash
cp .env.example .env
```

### 2. 依存関係のインストール

```bash
uv sync
```

### 3. ローカル開発サーバー起動

```bash
uv run uvicorn src.main:app --reload
```

## デプロイ

### 前提条件

1. Google Cloudプロジェクトの作成
2. 以下のAPIの有効化:
   - Cloud Run API
   - Cloud Build API
   - Vertex AI API
   - Secret Manager API
   - Artifact Registry API

### Secret Managerの設定

以下のシークレットをSecret Managerに作成します。

```bash
# プロジェクトIDを設定
PROJECT_ID="blocks-gn-asakaguchi-2nd"

# Slack署名検証シークレット
echo -n "your-slack-signing-secret" | \
  gcloud secrets create slack-signing-secret --data-file=- --project="$PROJECT_ID"

# Slack Botトークン
echo -n "xoxb-your-bot-token" | \
  gcloud secrets create slack-bot-token --data-file=- --project="$PROJECT_ID"

# MCPエンドポイント
echo -n "https://your-mcp-server.run.app" | \
  gcloud secrets create mcp-endpoint --data-file=- --project="$PROJECT_ID"

# MCP Bearerトークン（オプション）
echo -n "your-mcp-bearer-token" | \
  gcloud secrets create mcp-bearer-token --data-file=- --project="$PROJECT_ID"
```

### サービスアカウントのセットアップ

Cloud RunおよびCloud Buildで使用する専用サービスアカウントをセットアップします。

```bash
PROJECT_ID="blocks-gn-asakaguchi-2nd"
SA_EMAIL="slack-bot-mcp-assistant@${PROJECT_ID}.iam.gserviceaccount.com"

# サービスアカウント作成
gcloud iam service-accounts create slack-bot-mcp-assistant \
  --display-name="Slack Bot MCP Assistant Service Account" \
  --project="${PROJECT_ID}"

# Cloud Run実行時に必要な権限
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/secretmanager.secretAccessor"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/aiplatform.user"

# Cloud Buildデプロイに必要な権限
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/logging.logWriter"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/storage.objectViewer"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/storage.objectCreator"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/artifactregistry.writer"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/run.admin"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/iam.serviceAccountUser"
```

**付与される権限の説明:**

- `roles/secretmanager.secretAccessor` - Secret Managerからシークレット読み取り（Cloud Run実行時）
- `roles/aiplatform.user` - Vertex AI APIの使用（Cloud Run実行時）
- `roles/logging.logWriter` - Cloud Loggingへのログ書き込み（Cloud Build実行時）
- `roles/storage.objectViewer` - GCSからソースコード読み取り（Cloud Build実行時）
- `roles/storage.objectCreator` - GCSへビルド成果物書き込み（Cloud Build実行時）
- `roles/artifactregistry.writer` - Artifact RegistryへDockerイメージプッシュ（Cloud Build実行時）
- `roles/run.admin` - Cloud Runサービスのデプロイ（Cloud Build実行時）
- `roles/iam.serviceAccountUser` - サービスアカウントの使用（Cloud Build実行時）

### Cloud Runへのデプロイ

```bash
./deploy.sh blocks-gn-asakaguchi-2nd asia-northeast1
```

または、Cloud Buildを直接実行:

```bash
gcloud builds submit --config=cloudbuild.yaml --project=blocks-gn-asakaguchi-2nd
```

**注意:** デプロイには専用のサービスアカウント `slack-bot-mcp-assistant@blocks-gn-asakaguchi-2nd.iam.gserviceaccount.com` が使用されます。デフォルトのCompute Engine サービスアカウントは使用しません。

## Slack App設定

### 1. Slack Appの作成

1. [Slack API](https://api.slack.com/apps) から新しいアプリを作成
2. OAuth & Permissions で以下のスコープを追加:
   - `app_mentions:read`
   - `chat:write`
   - `channels:history`

### 2. Event Subscriptionsの設定

1. Event Subscriptions を有効化
2. Request URL に Cloud Run の URL + `/slack/events` を設定
   - 例: `https://slack-mcp-assistant-xxxxx.run.app/slack/events`
3. Subscribe to bot events に `app_mention` を追加

### 3. App Homeの設定

1. App Home で "Allow users to send Slash commands and messages from the messages tab" を有効化

## 環境変数

| 変数名 | 説明 | デフォルト |
|--------|------|-----------|
| `SLACK_SIGNING_SECRET` | Slack署名検証用シークレット | - |
| `SLACK_BOT_TOKEN` | Slack Botトークン | - |
| `MCP_ENDPOINT` | MCPサーバーのエンドポイントURL | - |
| `MCP_BEARER_TOKEN` | MCP認証用Bearerトークン（オプション） | None |
| `VERTEX_PROJECT_ID` | Google CloudプロジェクトID | - |
| `VERTEX_LOCATION` | Vertex AIのロケーション | asia-northeast1 |
| `VERTEX_MODEL_ID_FRONT` | 前段LLMモデルID | gemini-2.0-flash-exp |
| `VERTEX_MODEL_ID_BACK` | 後段LLMモデルID | gemini-2.0-flash-exp |
| `LOG_LEVEL` | ログレベル | INFO |
| `PORT` | アプリケーションのポート番号（Cloud Runでは自動設定） | 8080 |

## エンドポイント

### `GET /health`

ヘルスチェックエンドポイント

```json
{
  "status": "ok",
  "message": "Slack Bot is running"
}
```

### `POST /slack/events`

Slack Events APIエンドポイント

- URL Verification対応
- `app_mention` イベント処理

## ワークフロー

1. Slackでボットをメンション
2. 前段LLM: ユーザー発話を分析し、MCPツール呼び出し計画を生成
3. MCPサーバー: 計画に基づいてツールを実行
4. 後段LLM: MCP結果を元に自然言語応答を生成
5. Slackへ返信

## トラブルシューティング

### ログの確認

```bash
# Cloud Runログを確認
gcloud run services logs read slack-mcp-assistant \
  --region=asia-northeast1
```

### デバッグ

ローカルでデバッグする場合:

```bash
# ログレベルをDEBUGに設定
export LOG_LEVEL=DEBUG
uv run uvicorn src.main:app --reload
```

## ライセンス

このプロジェクトはMITライセンスの下で公開されています。
