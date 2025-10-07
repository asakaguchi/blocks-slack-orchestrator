# Slack Bot Backend Dockerfile
# マルチステージビルドでuvを使用

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

WORKDIR /app

# uvによる依存関係のインストール
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# アプリケーションコードをコピー
COPY src ./src

# ランタイムステージ
FROM python:3.12-slim-bookworm

WORKDIR /app

# 必要なシステムパッケージをインストール
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# ビルドステージから依存関係とアプリケーションをコピー
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/src /app/src

# 環境変数を設定
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080

# ポート設定（Cloud Runはデフォルトで8080を使用）
EXPOSE 8080

# ヘルスチェック（PORT環境変数を使用）
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://localhost:{os.getenv(\"PORT\", \"8080\")}/health')"

# アプリケーション起動（PORT環境変数を使用、デフォルトは8080）
CMD ["sh", "-c", "uvicorn src.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
