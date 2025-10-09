"""MCPクライアントモジュール.

MCP ServerへHTTP APIでアクセスし、ツール呼び出しを行う。
MCPサーバーはServer-Sent Events (SSE)を使用するため、
Accept: text/event-streamヘッダーが必須。
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from httpx_sse import aconnect_sse

from src.utils.retry import async_retry

logger = logging.getLogger(__name__)

# リトライ設定
MAX_RETRIES = 2
RETRY_DELAY = 1.0  # 秒


class MCPClient:
    """MCPクライアントクラス."""

    def __init__(
        self,
        endpoint: str,
        bearer_token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        """初期化.

        Args:
            endpoint: MCPサーバーのエンドポイントURL（/mcp/など、末尾スラッシュ推奨）
            bearer_token: Bearer認証トークン（オプション）
            timeout: タイムアウト時間（秒）
        """
        # FastMCPは /mcp/ (末尾スラッシュ付き) を標準とする
        # 末尾スラッシュがない場合は追加して307リダイレクトを回避
        self.endpoint = endpoint if endpoint.endswith("/") else endpoint + "/"
        self.bearer_token = bearer_token
        self.timeout = timeout
        self.session_id: str | None = None
        self._request_id_counter = 0
        self._retry_counter = [0]  # リトライ回数を記録（リスト参照渡し用）

    @property
    def retry_count(self) -> int:
        """リトライ回数を取得する.

        Returns:
            int: リトライ回数
        """
        return self._retry_counter[0]

    def _get_next_request_id(self) -> int:
        """次のリクエストIDを取得する.

        Returns:
            int: リクエストID
        """
        self._request_id_counter += 1
        return self._request_id_counter

    def _get_headers(self, include_session: bool = False) -> dict[str, str]:
        """HTTPヘッダーを取得する.

        MCPサーバーはJSON-RPC over SSEで動作し、以下のヘッダーが必須：
        - Accept: application/json, text/event-stream（両方必要）
        - Content-Type: application/json

        Args:
            include_session: セッションIDヘッダーを含めるか

        Returns:
            dict[str, str]: HTTPヘッダー
        """
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
        if include_session and self.session_id:
            headers["mcp-session-id"] = self.session_id
        return headers

    async def _do_initialize(self) -> bool:
        """MCPセッション初期化の実処理.

        JSON-RPC 2.0形式でinitializeメソッドを呼び出し、
        SSEストリームからレスポンスを受信してsessionIdを取得する。

        Returns:
            bool: 成功時True、失敗時False
        """
        try:
            headers = self._get_headers(include_session=False)
            request_url = self.endpoint  # /mcp/ または /mcp

            # JSON-RPC 2.0形式のinitializeリクエスト
            jsonrpc_request = {
                "jsonrpc": "2.0",
                "id": self._get_next_request_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "slack-bot-mcp-client",
                        "version": "1.0.0",
                    },
                },
            }

            logger.info(
                "MCPセッション初期化リクエスト送信",
                extra={
                    "url": request_url,
                    "headers": {k: v for k, v in headers.items() if k != "Authorization"},
                },
            )

            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with aconnect_sse(
                    client,
                    "POST",
                    request_url,
                    headers=headers,
                    content=json.dumps(jsonrpc_request).encode("utf-8"),
                ) as event_source:
                    # SSEストリームから最初のイベントを受信
                    async for sse in event_source.aiter_sse():
                        data = json.loads(sse.data)

                        # JSON-RPCレスポンスからsessionIdを取得
                        if "result" in data:
                            # サーバーがmcp-session-idヘッダーでセッションIDを返す
                            # または、レスポンスヘッダーから取得する必要がある
                            response_headers = event_source.response.headers
                            self.session_id = response_headers.get("mcp-session-id")

                            logger.info(
                                "MCPセッション初期化成功",
                                extra={"session_id": self.session_id},
                            )
                            return True
                        elif "error" in data:
                            logger.error(f"MCPセッション初期化エラー: {data['error']}")
                            return False

                # ストリームが空の場合
                logger.error("MCPセッション初期化: SSEストリームが空")
                return False
        except httpx.HTTPStatusError as e:
            logger.error(
                f"MCPセッション初期化HTTPエラー: status={e.response.status_code}",
                extra={
                    "endpoint": self.endpoint,
                    "status_code": e.response.status_code,
                    "response_text": e.response.text[:500],
                },
            )
            raise
        except httpx.RequestError as e:
            logger.error(
                f"MCPセッション初期化リクエストエラー: {type(e).__name__}",
                extra={
                    "endpoint": self.endpoint,
                    "error_type": type(e).__name__,
                    "error_detail": str(e),
                },
            )
            raise
        except Exception as e:
            logger.error(
                f"MCPセッション初期化予期しないエラー: {type(e).__name__}",
                extra={
                    "endpoint": self.endpoint,
                    "error_type": type(e).__name__,
                    "error_detail": str(e),
                },
            )
            raise

    async def initialize(self) -> bool:
        """MCPセッションを初期化する.

        Returns:
            bool: 成功時True、失敗時False
        """
        result = await async_retry(
            self._do_initialize,
            max_retries=MAX_RETRIES,
            retry_delay=RETRY_DELAY,
            retry_counter=self._retry_counter,
            operation_name="MCPセッション初期化",
        )
        return result if result is not None else False

    async def _do_call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any] | None:
        """MCPツール呼び出しの実処理.

        JSON-RPC 2.0形式でtools/callメソッドを呼び出す。

        Args:
            tool_name: ツール名
            arguments: ツール引数

        Returns:
            dict[str, Any] | None: ツール実行結果、失敗時はNone
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            # JSON-RPC 2.0形式のtools/callリクエスト
            jsonrpc_request = {
                "jsonrpc": "2.0",
                "id": self._get_next_request_id(),
                "method": "tools/call",
                "params": {
                    "name": tool_name,
                    "arguments": arguments,
                },
            }

            async with aconnect_sse(
                client,
                "POST",
                self.endpoint,
                headers=self._get_headers(include_session=True),
                content=json.dumps(jsonrpc_request).encode("utf-8"),
            ) as event_source:
                # SSEストリームから最初のイベントを受信
                async for sse in event_source.aiter_sse():
                    data = json.loads(sse.data)

                    # JSON-RPCレスポンス処理
                    if "result" in data:
                        logger.info(
                            "MCPツール呼び出し成功",
                            extra={"tool": tool_name, "arguments": arguments},
                        )
                        # resultフィールドを返す
                        result: dict[str, Any] = data["result"]
                        return result
                    elif "error" in data:
                        logger.error(f"MCPツール呼び出しエラー: {data['error']}")
                        return None

            # ストリームが空の場合
            logger.error("MCPツール呼び出し: SSEストリームが空")
            return None

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any] | None:
        """MCPツールを呼び出す.

        Args:
            tool_name: ツール名
            arguments: ツール引数

        Returns:
            dict[str, Any] | None: ツール実行結果、失敗時はNone
        """
        if not self.session_id:
            logger.error("MCPセッションが初期化されていません")
            return None

        return await async_retry(
            self._do_call_tool,
            tool_name,
            arguments,
            max_retries=MAX_RETRIES,
            retry_delay=RETRY_DELAY,
            retry_counter=self._retry_counter,
            operation_name=f"MCPツール呼び出し ({tool_name})",
        )

    async def close(self) -> bool:
        """MCPセッションを終了する.

        Returns:
            bool: 成功時True、失敗時False
        """
        if not self.session_id:
            return True

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.endpoint}/close",
                    headers=self._get_headers(),
                    json={"sessionId": self.session_id},
                )
                response.raise_for_status()
                logger.info(
                    "MCPセッション終了成功",
                    extra={"session_id": self.session_id},
                )
                self.session_id = None
                return True
        except Exception as e:
            logger.error(f"MCPセッション終了失敗: {e}")
            return False
