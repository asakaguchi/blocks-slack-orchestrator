#!/bin/bash
# Cloud Run デプロイスクリプト
# Usage: ./deploy.sh [PROJECT_ID] [REGION]

set -e

# 引数チェック
PROJECT_ID=${1:-""}
REGION=${2:-"asia-northeast1"}

if [ -z "$PROJECT_ID" ]; then
  echo "Error: PROJECT_ID is required"
  echo "Usage: ./deploy.sh [PROJECT_ID] [REGION]"
  exit 1
fi

echo "=== Cloud Run デプロイ開始 ==="
echo "Project ID: $PROJECT_ID"
echo "Region: $REGION"

# gcloud設定
gcloud config set project "$PROJECT_ID"

# Artifact Registryリポジトリ作成（存在しない場合）
echo "Artifact Registryリポジトリを確認中..."
if ! gcloud artifacts repositories describe slack-bot --location="$REGION" &>/dev/null; then
  echo "Artifact Registryリポジトリを作成中..."
  gcloud artifacts repositories create slack-bot \
    --repository-format=docker \
    --location="$REGION" \
    --description="Slack Bot Docker images"
fi

# Secret Managerシークレット作成ガイド
echo ""
echo "=== Secret Manager設定 ==="
echo "以下のシークレットがSecret Managerに設定されている必要があります："
echo "  - slack-signing-secret"
echo "  - slack-bot-token"
echo "  - mcp-endpoint"
echo "  - mcp-bearer-token (オプション)"
echo ""
echo "シークレット作成例："
echo "  gcloud secrets create slack-signing-secret --data-file=-"
echo "  gcloud secrets create slack-bot-token --data-file=-"
echo "  gcloud secrets create mcp-endpoint --data-file=-"
echo ""

# Cloud Buildを実行
echo "=== Cloud Build実行 ==="
gcloud builds submit \
  --config=cloudbuild.yaml \
  --substitutions=_REGION="$REGION" \
  .

echo ""
echo "=== デプロイ完了 ==="
echo "Service URL:"
gcloud run services describe slack-mcp-assistant \
  --region="$REGION" \
  --format="value(status.url)"
