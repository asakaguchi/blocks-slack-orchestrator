"""Slackクライアントモジュール.

Slack Web APIを使用してメッセージを送信する。
"""

from __future__ import annotations

import logging

from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient

logger = logging.getLogger(__name__)


class SlackClient:
    """Slackクライアントクラス."""

    def __init__(self, bot_token: str) -> None:
        """初期化.

        Args:
            bot_token: Slack Botトークン
        """
        self.client = AsyncWebClient(token=bot_token)

    async def post_message(
        self,
        channel: str,
        text: str,
        thread_ts: str | None = None,
    ) -> dict[str, str] | None:
        """Slackにメッセージを投稿する.

        Args:
            channel: 投稿先チャンネルID
            text: メッセージテキスト
            thread_ts: スレッドタイムスタンプ（スレッド返信の場合）

        Returns:
            dict[str, str] | None: 投稿結果、失敗時はNone
        """
        try:
            response = await self.client.chat_postMessage(
                channel=channel,
                text=text,
                thread_ts=thread_ts,
            )
            logger.info(
                "Slackメッセージ投稿成功",
                extra={
                    "channel": channel,
                    "thread_ts": thread_ts,
                },
            )
            return {"ok": "true", "ts": response["ts"]}
        except SlackApiError as e:
            logger.error(
                f"Slackメッセージ投稿失敗: {e.response['error']}",
                extra={
                    "channel": channel,
                    "error": e.response["error"],
                },
            )
            return None
