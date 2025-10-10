"""Slack Bot FastAPIアプリケーション.

Slack Events APIを受け付け、LLM + MCPで応答を生成する。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from pydantic import BaseModel

from src.config import get_settings
from src.mcp.client import MCPClient
from src.slack.client import SlackClient
from src.slack.verification import SlackSignatureVerifier
from src.utils.logging import setup_logging
from src.vertex_ai.client import VertexAIClient
from src.workflows.bot_flow import BotWorkflow

# 設定読み込み
settings = get_settings()

# ログ設定
setup_logging(settings.log_level)
logger = logging.getLogger(__name__)

# グローバルクライアント（ステートレスなもののみ）
slack_client: SlackClient | None = None
signature_verifier: SlackSignatureVerifier | None = None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:  # noqa: ARG001
    """アプリケーションライフサイクル管理."""
    # 型ヒント用の戻り値アノテーションを追加する必要がないため、明示的なyieldを使用
    global slack_client, signature_verifier

    # 初期化
    logger.info("アプリケーション初期化開始")

    signature_verifier = SlackSignatureVerifier(settings.slack_signing_secret)
    slack_client = SlackClient(settings.slack_bot_token)

    logger.info("アプリケーション初期化完了")

    yield

    # クリーンアップ
    logger.info("アプリケーション終了")


app = FastAPI(
    title="Slack Bot API",
    description="Slack連携MCPアシスタント",
    version="0.1.0",
    lifespan=lifespan,
)


class HealthResponse(BaseModel):
    """Health check response model."""

    status: str
    message: str


@app.get("/health")
async def health() -> HealthResponse:
    """Health check endpoint."""
    return HealthResponse(
        status="ok",
        message="Slack Bot is running",
    )


async def process_app_mention_event(event: dict[str, Any]) -> None:
    """app_mentionイベントを処理する（バックグラウンド実行）.

    Args:
        event: Slackイベントペイロード
    """
    try:
        channel = event.get("channel")
        text = event.get("text", "")
        thread_ts = event.get("thread_ts") or event.get("ts")

        # Botメンションを除去
        # @bot_nameの形式を除去
        cleaned_text = text.split(">", 1)[-1].strip() if ">" in text else text

        # グローバルクライアントの確認
        if not slack_client:
            logger.error("Slackクライアントが初期化されていません")
            return

        # channelがstrであることを保証
        if not isinstance(channel, str):
            logger.error(f"channelがstr型ではありません: {channel}")
            return

        # リクエスト毎にVertexAIClient、MCPClient、BotWorkflowを生成
        # （並列処理時の状態競合を防ぐ）
        vertex_ai_client = VertexAIClient(
            project_id=settings.vertex_project_id,
            location=settings.vertex_location,
            model_id_front=settings.vertex_model_id_front,
            model_id_back=settings.vertex_model_id_back,
        )
        mcp_client = MCPClient(
            endpoint=settings.mcp_endpoint,
            bearer_token=settings.mcp_bearer_token,
        )
        bot_workflow = BotWorkflow(
            slack_client=slack_client,
            vertex_ai_client=vertex_ai_client,
            mcp_client=mcp_client,
        )

        await bot_workflow.process_mention(
            channel=channel,
            user_message=cleaned_text,
            thread_ts=thread_ts,
        )
    except Exception as e:
        logger.error(f"app_mentionイベント処理中にエラー: {e}")


@app.post("/slack/events")
async def handle_slack_events(
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """Slack Events APIエンドポイント.

    Args:
        request: FastAPI Request
        background_tasks: BackgroundTasks

    Returns:
        dict[str, Any]: レスポンス
    """
    # リクエストボディを取得
    body = await request.body()
    payload = await request.json()

    # Slack署名検証
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")

    if not signature_verifier:
        raise HTTPException(status_code=500, detail="署名検証器が初期化されていません")

    try:
        is_valid = signature_verifier.verify(timestamp, body, signature)
        if not is_valid:
            raise HTTPException(status_code=403, detail="不正な署名です")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None

    # URL Verification
    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}

    # イベント処理
    event = payload.get("event", {})
    event_type = event.get("type")

    if event_type == "app_mention":
        # バックグラウンドで処理
        background_tasks.add_task(process_app_mention_event, event)
        logger.info("app_mentionイベントをバックグラウンドで処理中")

    return {"ok": True}


if __name__ == "__main__":
    import os

    import uvicorn

    # Cloud RunのPORT環境変数を優先、なければsettings.portを使用
    port = int(os.getenv("PORT", settings.port))

    uvicorn.run(
        "src.main:app",
        host="0.0.0.0",
        port=port,
        reload=True,
    )
