"""Vertex AI LLMクライアントモジュール.

Vertex AI Gemini APIを使用してLLM呼び出しを行う。
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from google.cloud import aiplatform
from vertexai.generative_models import GenerationConfig, GenerativeModel

from src.utils.retry import async_retry

logger = logging.getLogger(__name__)

# リトライ設定
MAX_RETRIES = 2
RETRY_DELAY = 1.0  # 秒


class VertexAIClient:
    """Vertex AI LLMクライアントクラス."""

    def __init__(
        self,
        project_id: str,
        location: str,
        model_id_front: str,
        model_id_back: str,
    ) -> None:
        """初期化.

        Args:
            project_id: Google CloudプロジェクトID
            location: Vertex AIのロケーション
            model_id_front: 前段LLMモデルID
            model_id_back: 後段LLMモデルID
        """
        # Vertex AI初期化（ADC認証を使用）
        aiplatform.init(project=project_id, location=location)

        self.project_id = project_id
        self.location = location
        self.model_id_front = model_id_front
        self.model_id_back = model_id_back

        # モデルインスタンスを作成
        self.front_model = GenerativeModel(model_id_front)
        self.back_model = GenerativeModel(model_id_back)

        # リトライ回数を記録（リスト参照渡し用）
        self._front_retry_counter = [0]
        self._back_retry_counter = [0]

    @property
    def front_retry_count(self) -> int:
        """前段LLMのリトライ回数を取得する.

        Returns:
            int: リトライ回数
        """
        return self._front_retry_counter[0]

    @property
    def back_retry_count(self) -> int:
        """後段LLMのリトライ回数を取得する.

        Returns:
            int: リトライ回数
        """
        return self._back_retry_counter[0]

    async def _do_call_front_llm(self, prompt: str) -> dict[str, Any]:
        """前段LLM呼び出しの実処理.

        Args:
            prompt: プロンプト

        Returns:
            dict[str, Any]: LLMレスポンス（JSON）

        Raises:
            ValueError: レスポンスが空、またはdict型でない場合
            json.JSONDecodeError: JSONパース失敗時
        """
        # JSON出力を強制するための設定
        generation_config = GenerationConfig(
            temperature=0.2,
            max_output_tokens=2048,
            response_mime_type="application/json",
        )

        # 同期APIを非同期実行
        response = await asyncio.to_thread(
            self.front_model.generate_content,
            prompt,
            generation_config=generation_config,
        )

        if not response.text:
            raise ValueError("前段LLMレスポンスが空です")

        # JSONパース
        parsed_result = json.loads(response.text)
        # 辞書型であることを保証
        if not isinstance(parsed_result, dict):
            raise ValueError(f"前段LLMレスポンスがdict型ではありません: {type(parsed_result)}")

        logger.info(
            "前段LLM呼び出し成功",
            extra={"tool_calls": parsed_result.get("tool_calls", [])},
        )
        return parsed_result

    async def call_front_llm(self, prompt: str) -> dict[str, Any] | None:
        """前段LLM（ツール計画）を呼び出す.

        Args:
            prompt: プロンプト

        Returns:
            dict[str, Any] | None: LLMレスポンス（JSON）、失敗時はNone
        """
        result: dict[str, Any] | None = await async_retry(
            self._do_call_front_llm,
            prompt,
            max_retries=MAX_RETRIES,
            retry_delay=RETRY_DELAY,
            retry_counter=self._front_retry_counter,
            operation_name="前段LLM呼び出し",
        )
        return result

    async def _do_call_back_llm(self, prompt: str) -> str:
        """後段LLM呼び出しの実処理.

        Args:
            prompt: プロンプト

        Returns:
            str: LLMレスポンス（テキスト）

        Raises:
            ValueError: レスポンスが空の場合
        """
        generation_config = GenerationConfig(
            temperature=0.7,
            max_output_tokens=2048,
        )

        # 同期APIを非同期実行
        response = await asyncio.to_thread(
            self.back_model.generate_content,
            prompt,
            generation_config=generation_config,
        )

        if not response.text:
            raise ValueError("後段LLMレスポンスが空です")

        logger.info("後段LLM呼び出し成功")
        return response.text

    async def call_back_llm(self, prompt: str) -> str | None:
        """後段LLM（応答生成）を呼び出す.

        Args:
            prompt: プロンプト

        Returns:
            str | None: LLMレスポンス（テキスト）、失敗時はNone
        """
        result: str | None = await async_retry(
            self._do_call_back_llm,
            prompt,
            max_retries=MAX_RETRIES,
            retry_delay=RETRY_DELAY,
            retry_counter=self._back_retry_counter,
            operation_name="後段LLM呼び出し",
        )
        return result

    async def call_back_llm_without_retry(self, prompt: str, current_retry_count: int = 0) -> str:
        """後段LLM（応答生成）をリトライなしで呼び出す.

        このメソッドはワークフローレベルでリトライを制御する場合に使用する。
        リトライ回数を引数で受け取り、内部カウンタを更新する。

        Args:
            prompt: プロンプト
            current_retry_count: 現在のリトライ回数（ワークフロー側で管理）

        Returns:
            str: LLMレスポンス（テキスト）

        Raises:
            ValueError: レスポンスが空の場合
            Exception: LLM呼び出しに失敗した場合
        """
        # リトライ回数を更新
        self._back_retry_counter[0] = current_retry_count
        # リトライなしで実行
        return await self._do_call_back_llm(prompt)
