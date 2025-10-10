"""MCPレスポンス整形機能.

MCPから返された生データを後段LLMが扱いやすい形式に整形する。
仕様20章4節のcontext構造を生成する。
"""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

# ツールごとの最大件数
MAX_RESULTS = {
    "search_blocks": 5,
    "list_blocks_in_category": 10,
    "get_block_details": 1,
    "list_categories": 100,  # カテゴリは全件表示
}

# ツールごとに抽出するフィールド
EXTRACT_FIELDS = {
    "search_blocks": ["identifier", "title", "category", "overview"],
    "list_blocks_in_category": ["identifier", "title", "overview"],
    "get_block_details": [
        "identifier",
        "title",
        "category",
        "overview",
        "properties",
        "properties_count",
        "usage_examples",
        "sections",
        "full_content",
    ],
    "list_categories": ["name", "description"],
}


def format_mcp_results(
    tool_results: list[dict[str, Any]],
    mcp_retry_count: int = 0,
    vertex_front_retry_count: int = 0,
    vertex_back_retry_count: int = 0,
) -> dict[str, Any]:
    """MCPツール実行結果を整形し、context構造を生成する.

    Args:
        tool_results: MCPツール実行結果のリスト
        mcp_retry_count: MCPクライアントのリトライ回数
        vertex_front_retry_count: Vertex AI前段LLMのリトライ回数
        vertex_back_retry_count: Vertex AI後段LLMのリトライ回数（初期値0、実行後に更新）

    Returns:
        dict[str, Any]: 整形されたcontext構造

    Note:
        vertex_back_retry_count は後段LLM呼び出し前は0、呼び出し後に実際の値で更新される。
        これにより後段LLMはフィールドの存在を認識でき、仕様の「後段LLMでも利用可能」
        要件を満たす（初期値として0を参照可能）。
    """
    formatted_results: list[dict[str, Any]] = []

    for tool_result in tool_results:
        # システムエラー（MCP初期化失敗など）の場合
        if tool_result.get("error") == "system_error":
            formatted_results.append(tool_result)
            continue

        tool_name = tool_result.get("tool")
        arguments = tool_result.get("arguments", {})
        raw_result = tool_result.get("result")
        error = tool_result.get("error")

        if error:
            # エラーがある場合はそのまま記録
            formatted_results.append(
                {
                    "tool": tool_name,
                    "arguments": arguments,
                    "error": error,
                }
            )
            continue

        if not raw_result:
            logger.warning(f"ツール '{tool_name}' の結果が空です")
            formatted_results.append(
                {
                    "tool": tool_name,
                    "arguments": arguments,
                    "data": [],
                    "count": 0,
                }
            )
            continue

        # tool_nameがstrであることを保証
        if not isinstance(tool_name, str):
            logger.error(f"tool_nameがstr型ではありません: {tool_name}")
            continue

        # ツール別に整形処理を実行
        formatted_data = _format_by_tool(tool_name, raw_result)

        formatted_results.append(
            {
                "tool": tool_name,
                "arguments": arguments,
                "data": formatted_data,
                "count": len(formatted_data) if isinstance(formatted_data, list) else 1,
            }
        )

    return {
        "context": formatted_results,
        "summary": _create_summary(
            formatted_results,
            mcp_retry_count,
            vertex_front_retry_count,
            vertex_back_retry_count,
        ),
    }


def _decode_mcp_response(raw_result: Any) -> Any:
    """MCPレスポンスをデコードする.

    FastMCP形式のレスポンス（content[0].text にJSON文字列）を
    実際のデータ構造にパースする。

    Args:
        raw_result: MCPサーバーからの生レスポンス

    Returns:
        Any: デコードされたデータ
    """
    # FastMCP形式: {"content": [{"type": "text", "text": "{...}"}], "isError": false}
    if isinstance(raw_result, dict) and "content" in raw_result:
        content = raw_result.get("content", [])
        if content and isinstance(content, list) and len(content) > 0:
            first_content = content[0]
            if isinstance(first_content, dict) and "text" in first_content:
                text = first_content["text"]
                try:
                    # JSON文字列をパース
                    return json.loads(text)
                except json.JSONDecodeError as e:
                    logger.warning(
                        f"MCP content.text のJSONパース失敗: {e}",
                        extra={"text": text[:200]},
                    )
                    return raw_result
    # FastMCP形式でない場合はそのまま返す
    return raw_result


def _format_by_tool(tool_name: str, raw_result: Any) -> Any:
    """ツール名に基づいてレスポンスを整形する.

    Args:
        tool_name: ツール名
        raw_result: 生のMCPレスポンス

    Returns:
        Any: 整形されたデータ
    """
    # まずMCPレスポンスをデコード
    decoded_result = _decode_mcp_response(raw_result)

    if tool_name == "search_blocks":
        return _format_search_blocks(decoded_result)
    elif tool_name == "list_blocks_in_category":
        return _format_list_blocks_in_category(decoded_result)
    elif tool_name == "get_block_details":
        return _format_get_block_details(decoded_result)
    elif tool_name == "list_categories":
        return _format_list_categories(decoded_result)
    else:
        logger.warning(f"未知のツール名です: {tool_name}")
        return raw_result


def _format_list_result(
    raw_result: Any,
    tool_name: str,
    max_items: int | None = None,
) -> list[dict[str, Any]]:
    """リスト型の結果を整形する（共通処理）.

    Args:
        raw_result: 生のMCPレスポンス
        tool_name: ツール名
        max_items: 最大件数（Noneの場合は全件）

    Returns:
        list[dict[str, Any]]: 整形されたデータ
    """
    # FastMCP形式の場合、results フィールドからリストを取得
    results_list: Any = raw_result
    if isinstance(raw_result, dict):
        if "results" in raw_result:
            results_list = raw_result["results"]
        elif "tools" in raw_result:  # tools/list の場合
            results_list = raw_result["tools"]
        elif "categories" in raw_result:  # list_categories の場合
            results_list = raw_result["categories"]

    if not isinstance(results_list, list):
        logger.warning(f"{tool_name}の結果がlist型ではありません: {type(results_list).__name__}")
        return []

    fields = EXTRACT_FIELDS.get(tool_name, [])
    items = results_list[:max_items] if max_items else results_list

    formatted = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if fields:
            formatted.append(_extract_fields(item, fields))
        else:
            # フィールド指定がない場合は全フィールドを含める
            formatted.append(item)

    return formatted


def _format_search_blocks(raw_result: Any) -> list[dict[str, Any]]:
    """search_blocksの結果を整形する.

    Args:
        raw_result: 生のMCPレスポンス

    Returns:
        list[dict[str, Any]]: 整形されたデータ（上位5件）
    """
    return _format_list_result(
        raw_result,
        "search_blocks",
        MAX_RESULTS["search_blocks"],
    )


def _format_list_blocks_in_category(raw_result: Any) -> list[dict[str, Any]]:
    """list_blocks_in_categoryの結果を整形する.

    Args:
        raw_result: 生のMCPレスポンス

    Returns:
        list[dict[str, Any]]: 整形されたデータ（上位10件）
    """
    return _format_list_result(
        raw_result,
        "list_blocks_in_category",
        MAX_RESULTS["list_blocks_in_category"],
    )


def _format_get_block_details(raw_result: Any) -> dict[str, Any]:
    """get_block_detailsの結果を整形する.

    Args:
        raw_result: 生のMCPレスポンス

    Returns:
        dict[str, Any]: 整形されたデータ
    """
    if not isinstance(raw_result, dict):
        logger.warning("get_block_detailsの結果がdict型ではありません")
        return {}

    fields = EXTRACT_FIELDS["get_block_details"]
    return _extract_fields(raw_result, fields)


def _format_list_categories(raw_result: Any) -> list[dict[str, Any]]:
    """list_categoriesの結果を整形する.

    Args:
        raw_result: 生のMCPレスポンス

    Returns:
        list[dict[str, Any]]: 整形されたデータ（全件）
    """
    return _format_list_result(raw_result, "list_categories", max_items=None)


def _extract_fields(data: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    """指定されたフィールドのみを抽出する.

    Args:
        data: 元データ
        fields: 抽出するフィールド名のリスト

    Returns:
        dict[str, Any]: 抽出されたフィールド
    """
    extracted = {}
    for field in fields:
        if field in data:
            extracted[field] = data[field]
        else:
            extracted[field] = None

    return extracted


def _create_summary(
    formatted_results: list[dict[str, Any]],
    mcp_retry_count: int = 0,
    vertex_front_retry_count: int = 0,
    vertex_back_retry_count: int = 0,
) -> dict[str, Any]:
    """実行結果のサマリーを生成する.

    Args:
        formatted_results: 整形された結果リスト
        mcp_retry_count: MCPクライアントのリトライ回数
        vertex_front_retry_count: Vertex AI前段LLMのリトライ回数
        vertex_back_retry_count: Vertex AI後段LLMのリトライ回数（初期値0、実行後に更新）

    Returns:
        dict[str, Any]: サマリー情報
    """
    total_tools = len(formatted_results)
    total_errors = sum(1 for r in formatted_results if "error" in r)
    total_system_errors = sum(1 for r in formatted_results if r.get("error") == "system_error")
    total_items = sum(r.get("count", 0) for r in formatted_results if "count" in r)

    summary = {
        "total_tools_executed": total_tools,
        "total_errors": total_errors,
        "total_data_items": total_items,
        "mcp_retry_count": mcp_retry_count,
        "vertex_front_retry_count": vertex_front_retry_count,
        "vertex_back_retry_count": vertex_back_retry_count,
    }

    # システムエラーがある場合は追加情報を含める
    if total_system_errors > 0:
        summary["has_system_error"] = True
        summary["system_error_count"] = total_system_errors

    return summary
