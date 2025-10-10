"""メインワークフロー.

Slack → LLM → MCP → 応答の全体フローを統合する。
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from src.mcp.client import MCPClient
from src.slack.client import SlackClient
from src.vertex_ai.client import MAX_RETRIES, RETRY_DELAY, VertexAIClient
from src.vertex_ai.prompts import create_back_prompt, create_front_prompt
from src.workflows.formatters import format_mcp_results
from src.workflows.validators import (
    ToolValidationError,
    create_fallback_response,
    validate_tool_plan,
)

logger = logging.getLogger(__name__)

DETAIL_FANOUT_LIMIT = 1


class BotWorkflow:
    """Botワークフロークラス."""

    def __init__(
        self,
        slack_client: SlackClient,
        vertex_ai_client: VertexAIClient,
        mcp_client: MCPClient,
    ) -> None:
        """初期化.

        Args:
            slack_client: Slackクライアント
            vertex_ai_client: Vertex AIクライアント
            mcp_client: MCPクライアント
        """
        self.slack_client = slack_client
        self.vertex_ai_client = vertex_ai_client
        self.mcp_client = mcp_client

    async def process_mention(
        self,
        channel: str,
        user_message: str,
        thread_ts: str | None = None,
    ) -> bool:
        """Slackメンションを処理する.

        Args:
            channel: チャンネルID
            user_message: ユーザーメッセージ
            thread_ts: スレッドタイムスタンプ（オプション）

        Returns:
            bool: 成功時True、失敗時False
        """
        try:
            logger.info(
                "メンション処理開始",
                extra={
                    "channel": channel,
                    "user_message": user_message,
                },
            )

            # 1. 前段LLM：ツール計画
            front_prompt = create_front_prompt(user_message)
            tool_plan = await self.vertex_ai_client.call_front_llm(front_prompt)

            logger.info(
                "前段LLM応答",
                extra={"tool_plan": tool_plan},
            )

            if not tool_plan:
                await self._send_error_response(
                    channel,
                    "申し訳ございません。質問を理解できませんでした。",
                    thread_ts,
                )
                return False

            # 1-1. ツール計画のバリデーション
            try:
                validated_tool_calls = validate_tool_plan(tool_plan)
            except ToolValidationError as e:
                logger.error(f"ツール計画のバリデーション失敗: {e}")
                fallback_message = create_fallback_response(str(e))
                await self._send_error_response(
                    channel,
                    fallback_message,
                    thread_ts,
                )
                return False

            # 2. MCPツール実行
            tool_results_data = await self._execute_mcp_tools(validated_tool_calls)

            # 2-1. 後段LLMをリトライ付きで実行し、リトライ回数を把握
            # 注: リトライ完了後に確定したリトライ回数を含めて context を生成する必要があるため、
            # ワークフローレベルでリトライを制御し、各試行で最新のリトライ回数を含めて
            # context を再生成する
            back_retry_count = 0
            response_text = None

            # 後段LLM呼び出し（リトライ付き）
            for attempt in range(MAX_RETRIES + 1):
                try:
                    # 現時点のリトライ回数を含めて context を生成
                    formatted_context = format_mcp_results(
                        tool_results_data["results"],
                        mcp_retry_count=tool_results_data["mcp_retry_count"],
                        vertex_front_retry_count=self.vertex_ai_client.front_retry_count,
                        vertex_back_retry_count=back_retry_count,
                    )

                    context_json = json.dumps(formatted_context, ensure_ascii=False, indent=2)
                    back_prompt = create_back_prompt(user_message, context_json)

                    # 公開APIを使用してリトライなしで後段LLMを呼び出す
                    # current_retry_count を渡すことで VertexAIClient のカウンタも更新される
                    response_text = await self.vertex_ai_client.call_back_llm_without_retry(
                        back_prompt, current_retry_count=back_retry_count
                    )
                    break  # 成功したらループを抜ける

                except Exception as e:
                    logger.error(f"後段LLM呼び出し失敗 (試行 {attempt + 1}/{MAX_RETRIES + 1}): {e}")
                    if attempt < MAX_RETRIES:  # まだリトライ可能
                        back_retry_count += 1
                        logger.info(f"リトライします ({attempt + 1}/{MAX_RETRIES})")
                        await asyncio.sleep(RETRY_DELAY)
                        continue
                    # 最終試行でも失敗
                    response_text = None
                    break

            if not response_text:
                await self._send_error_response(
                    channel,
                    "申し訳ございません。回答の生成に失敗しました。",
                    thread_ts,
                )
                return False

            # 4. Slack応答送信
            result = await self.slack_client.post_message(
                channel,
                response_text,
                thread_ts,
            )

            if result:
                logger.info("メンション処理完了")
                return True
            return False

        except Exception as e:
            logger.error(f"メンション処理中にエラー: {e}")
            await self._send_error_response(
                channel,
                "申し訳ございません。処理中にエラーが発生しました。",
                thread_ts,
            )
            return False

    async def _execute_mcp_tools(
        self,
        validated_tool_calls: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """MCPツールを実行する.

        Args:
            validated_tool_calls: バリデーション済みツール呼び出しリスト

        Returns:
            dict[str, Any]: ツール実行結果とリトライ回数を含む辞書
                - results: ツール実行結果のリスト
                - mcp_retry_count: MCPクライアントのリトライ回数
        """
        results: list[dict[str, Any]] = []

        if not validated_tool_calls:
            logger.info("実行するツールがありません")
            return {"results": results, "mcp_retry_count": 0}

        # MCPセッション初期化
        initialized = await self.mcp_client.initialize()
        if not initialized:
            logger.error("MCPセッション初期化失敗")
            # 初期化失敗時、再試行
            logger.info("MCPセッション再初期化を試みます")
            initialized = await self.mcp_client.initialize()
            if not initialized:
                logger.error("MCPセッション再初期化も失敗しました")
                # エラー情報を含む結果を返す（後段LLMがエラーを説明できるようにする）
                return {
                    "results": [
                        {
                            "error": "system_error",
                            "error_type": "mcp_initialization_failed",
                            "error_message": (
                                "MCPサーバーへの接続に失敗しました。"
                                "しばらく時間をおいて再度お試しください。"
                            ),
                            "technical_details": "MCP session initialization failed after retry",
                        }
                    ],
                    "mcp_retry_count": self.mcp_client.retry_count,
                }

        try:
            for tool_call in validated_tool_calls:
                tool_name = tool_call.get("tool")
                arguments = tool_call.get("arguments", {})

                # tool_nameがstrであることを保証（バリデーション済みなので通常は問題ない）
                if not isinstance(tool_name, str):
                    logger.error(f"tool_nameがstr型ではありません: {tool_name}")
                    continue

                logger.info(
                    f"MCPツール実行: {tool_name}",
                    extra={"arguments": arguments},
                )

                searched_identifiers: set[str] = set()

                result = await self.mcp_client.call_tool(tool_name, arguments)
                if result:
                    results.append(
                        {
                            "tool": tool_name,
                            "arguments": arguments,
                            "result": result,
                        }
                    )
                    # search_blocksの結果から不足する詳細情報を補完
                    if tool_name == "search_blocks":
                        identifiers = _extract_identifiers_from_search_result(result)
                        for identifier in identifiers:
                            if len(searched_identifiers) >= DETAIL_FANOUT_LIMIT:
                                break
                            if not identifier or identifier in searched_identifiers:
                                continue

                            detail_args = {"identifier": identifier}
                            logger.info(
                                "search結果に基づきget_block_detailsを自動実行します",
                                extra={"identifier": identifier},
                            )
                            detail_result = await self.mcp_client.call_tool(
                                "get_block_details",
                                detail_args,
                            )
                            if detail_result:
                                results.append(
                                    {
                                        "tool": "get_block_details",
                                        "arguments": detail_args,
                                        "result": detail_result,
                                    }
                                )
                            else:
                                results.append(
                                    {
                                        "tool": "get_block_details",
                                        "arguments": detail_args,
                                        "error": "ツール実行に失敗しました",
                                    }
                                )
                            searched_identifiers.add(identifier)
                else:
                    results.append(
                        {
                            "tool": tool_name,
                            "arguments": arguments,
                            "error": "ツール実行に失敗しました",
                        }
                    )
        finally:
            # MCPセッション終了
            await self.mcp_client.close()

        return {"results": results, "mcp_retry_count": self.mcp_client.retry_count}

    async def _send_error_response(
        self,
        channel: str,
        error_message: str,
        thread_ts: str | None = None,
    ) -> None:
        """エラーレスポンスをSlackに送信する.

        Args:
            channel: チャンネルID
            error_message: エラーメッセージ
            thread_ts: スレッドタイムスタンプ（オプション）
        """
        await self.slack_client.post_message(
            channel,
            error_message,
            thread_ts,
        )


def _extract_identifiers_from_search_result(raw_result: dict[str, Any]) -> list[str]:
    """search_blocksツールの結果からブロック識別子を抽出する."""

    if not isinstance(raw_result, dict):
        return []

    content = raw_result.get("content")
    if isinstance(content, list) and content and isinstance(content[0], dict):
        text = content[0].get("text")
        if isinstance(text, str):
            try:
                decoded = json.loads(text)
            except json.JSONDecodeError:
                logger.warning("search_blocks結果のJSONパースに失敗しました")
                decoded = None
            if isinstance(decoded, dict):
                raw_result = decoded

    results = raw_result.get("results") if isinstance(raw_result, dict) else None
    if not isinstance(results, list):
        return []

    identifiers: list[str] = []
    for item in results:
        if isinstance(item, dict):
            identifier = item.get("identifier")
            if isinstance(identifier, str) and identifier:
                identifiers.append(identifier)

    return identifiers
