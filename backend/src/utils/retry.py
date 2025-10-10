"""リトライユーティリティ.

非同期関数のリトライロジックを共通化する。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def async_retry(
    func: Callable[..., Any],
    *args: Any,
    max_retries: int = 2,
    retry_delay: float = 1.0,
    retry_counter: list[int] | None = None,
    operation_name: str = "操作",
    **kwargs: Any,
) -> Any:
    """非同期関数をリトライ機能付きで実行する.

    Args:
        func: 実行する非同期関数
        *args: 関数の位置引数
        max_retries: 最大リトライ回数
        retry_delay: リトライ間隔（秒）
        retry_counter: リトライ回数を記録するリスト（[0]でアクセス）
        operation_name: 操作名（ログ用）
        **kwargs: 関数のキーワード引数

    Returns:
        T | None: 関数の戻り値、失敗時はNone
    """
    for attempt in range(max_retries + 1):
        try:
            result = await func(*args, **kwargs)
            return result
        except Exception as e:
            logger.error(
                f"{operation_name}失敗 (試行 {attempt + 1}/{max_retries + 1}): {e}"
            )
            if attempt < max_retries:
                if retry_counter is not None:
                    retry_counter[0] += 1
                logger.info(f"リトライします ({attempt + 1}/{max_retries})")
                await asyncio.sleep(retry_delay)
                continue
            return None

    return None
