"""LLM出力とMCPツールのバリデーション機能.

前段LLMからのJSON出力を検証し、許可されたツール名と引数のスキーマをチェックする。
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

# 許可されたツールとその引数スキーマ
ALLOWED_TOOLS: dict[str, dict[str, Any]] = {
    "search_blocks": {
        "required": ["query"],
        "optional": ["category"],
        "types": {"query": str, "category": (str, type(None))},
    },
    "get_block_details": {
        "required": ["identifier"],
        "optional": [],
        "types": {"identifier": str},
    },
    "list_blocks_in_category": {
        "required": ["category"],
        "optional": [],
        "types": {"category": str},
    },
    "list_categories": {
        "required": [],
        "optional": [],
        "types": {},
    },
}


class ToolValidationError(Exception):
    """ツールバリデーションエラー."""

    pass


def validate_tool_plan(tool_plan: dict[str, Any]) -> list[dict[str, Any]]:
    """前段LLMの出力（ツール計画）をバリデーションする.

    Args:
        tool_plan: 前段LLMからの出力JSON

    Returns:
        list[dict[str, Any]]: 検証済みツール呼び出しリスト

    Raises:
        ToolValidationError: バリデーション失敗時
    """
    if not isinstance(tool_plan, dict):
        raise ToolValidationError("ツール計画がdict型ではありません")

    tool_calls = tool_plan.get("tool_calls")
    if not isinstance(tool_calls, list):
        raise ToolValidationError("tool_callsがlist型ではありません")

    validated_calls: list[dict[str, Any]] = []

    for i, tool_call in enumerate(tool_calls):
        if not isinstance(tool_call, dict):
            logger.warning(f"ツール呼び出し[{i}]がdict型ではありません。スキップします")
            continue

        try:
            validated_call = _validate_single_tool_call(tool_call, i)
            validated_calls.append(validated_call)
        except ToolValidationError as e:
            logger.warning(f"ツール呼び出し[{i}]のバリデーション失敗: {e}。スキップします")
            continue

    return validated_calls


def _validate_single_tool_call(
    tool_call: dict[str, Any],
    index: int,  # noqa: ARG001
) -> dict[str, Any]:
    """単一のツール呼び出しをバリデーションする.

    Args:
        tool_call: ツール呼び出し情報
        index: ツール呼び出しのインデックス（ログ用）

    Returns:
        dict[str, Any]: 検証済みツール呼び出し

    Raises:
        ToolValidationError: バリデーション失敗時
    """
    tool_name = tool_call.get("tool")
    if not isinstance(tool_name, str):
        raise ToolValidationError(f"ツール名が文字列ではありません: {tool_name}")

    # ツール名が許可リストに含まれるかチェック
    if tool_name not in ALLOWED_TOOLS:
        raise ToolValidationError(
            f"許可されていないツール名です: {tool_name}。"
            f"許可されたツール: {list(ALLOWED_TOOLS.keys())}"
        )

    arguments = tool_call.get("arguments")
    if not isinstance(arguments, dict):
        raise ToolValidationError(f"引数がdict型ではありません: {arguments}")

    # 引数スキーマの検証
    schema = ALLOWED_TOOLS[tool_name]
    validated_arguments = _validate_arguments(tool_name, arguments, schema)

    return {
        "tool": tool_name,
        "arguments": validated_arguments,
    }


def _validate_arguments(
    tool_name: str,
    arguments: dict[str, Any],
    schema: dict[str, Any],
) -> dict[str, Any]:
    """ツール引数をスキーマに対してバリデーションし、クリーンな引数を返す.

    Args:
        tool_name: ツール名（ログ用）
        arguments: 引数辞書
        schema: 引数スキーマ

    Returns:
        dict[str, Any]: 許可されたキーのみを含むクリーンな引数辞書

    Raises:
        ToolValidationError: バリデーション失敗時
    """
    required_keys = schema["required"]
    optional_keys = schema["optional"]
    type_checks = schema["types"]

    # 必須キーのチェック
    for key in required_keys:
        if key not in arguments:
            raise ToolValidationError(f"ツール '{tool_name}' の必須引数 '{key}' が不足しています")

    # 許可されていないキーのチェック（仕様: 未許可キーがあればエラー）
    allowed_keys = set(required_keys) | set(optional_keys)
    unknown_keys = set(arguments.keys()) - allowed_keys

    if unknown_keys:
        raise ToolValidationError(
            f"ツール '{tool_name}' に未許可の引数が含まれています: {unknown_keys}。"
            f"許可された引数: {allowed_keys}"
        )

    # 型チェック
    for key, value in arguments.items():
        if key in type_checks:
            expected_type = type_checks[key]
            if not isinstance(value, expected_type):
                raise ToolValidationError(
                    f"ツール '{tool_name}' の引数 '{key}' の型が不正です。"
                    f"期待: {expected_type}, 実際: {type(value)}"
                )

    return arguments


def create_fallback_response(error_message: str) -> str:  # noqa: ARG001
    """バリデーション失敗時のフォールバック応答を生成する.

    Args:
        error_message: エラーメッセージ

    Returns:
        str: ユーザー向けフォールバック応答
    """
    return (
        "申し訳ございません。ご質問の内容を正しく理解できませんでした。\n"
        "以下のような質問を試してみてください:\n"
        "• 「BigQueryに関連するブロックを検索して」\n"
        "• 「sqlブロックの詳細を教えて」\n"
        "• 「カテゴリ一覧を表示して」"
    )
