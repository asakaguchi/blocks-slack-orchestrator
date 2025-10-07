#!/bin/bash
# Cloud Run用サービスアカウントのセットアップスクリプト
# Usage: ./setup-service-account.sh [PROJECT_ID]

set -e

# 引数チェック
PROJECT_ID=${1:-"blocks-gn-asakaguchi-2nd"}

echo "=== Cloud Run用サービスアカウント設定開始 ==="
echo "Project ID: $PROJECT_ID"

# gcloud設定
gcloud config set project "$PROJECT_ID"

# サービスアカウント情報
SERVICE_ACCOUNT="slack-bot-mcp-assistant@${PROJECT_ID}.iam.gserviceaccount.com"

echo ""
echo "=== Step 1: サービスアカウント作成確認 ==="
if gcloud iam service-accounts describe "$SERVICE_ACCOUNT" &>/dev/null; then
  echo "✓ サービスアカウントは既に存在します: $SERVICE_ACCOUNT"
else
  echo "サービスアカウントを作成中..."
  gcloud iam service-accounts create slack-bot-mcp-assistant \
    --display-name="Slack Bot MCP Assistant Service Account" \
    --description="Cloud Run service account for Slack Bot with MCP integration"
  echo "✓ サービスアカウント作成完了"
fi

echo ""
echo "=== Step 2: Secret Managerアクセス権限付与 ==="
# Secret Manager Secret Accessor ロールを付与
for secret in slack-signing-secret slack-bot-token mcp-endpoint; do
  echo "シークレット '$secret' に権限を付与中..."
  gcloud secrets add-iam-policy-binding "$secret" \
    --member="serviceAccount:${SERVICE_ACCOUNT}" \
    --role="roles/secretmanager.secretAccessor" \
    --project="$PROJECT_ID" \
    --quiet 2>/dev/null || echo "  ⚠ シークレット '$secret' が存在しないか、既に権限が付与されています"
done
echo "✓ Secret Manager権限設定完了"

echo ""
echo "=== Step 3: Vertex AI権限付与 ==="
# Vertex AI User ロールを付与
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SERVICE_ACCOUNT}" \
  --role="roles/aiplatform.user" \
  --condition=None \
  --quiet
echo "✓ Vertex AI権限設定完了"

echo ""
echo "=== Step 4: Cloud Logging権限付与 ==="
# Logs Writer ロールを付与
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SERVICE_ACCOUNT}" \
  --role="roles/logging.logWriter" \
  --condition=None \
  --quiet
echo "✓ Cloud Logging権限設定完了"

echo ""
echo "=== Step 5: 設定確認 ==="
echo "サービスアカウント: $SERVICE_ACCOUNT"
echo ""
echo "付与されたロール:"
gcloud projects get-iam-policy "$PROJECT_ID" \
  --flatten="bindings[].members" \
  --filter="bindings.members:serviceAccount:${SERVICE_ACCOUNT}" \
  --format="table(bindings.role)"

echo ""
echo "=== セットアップ完了 ==="
echo "次のコマンドでデプロイを実行してください:"
echo "  cd /workspace/backend"
echo "  ./deploy.sh $PROJECT_ID"
