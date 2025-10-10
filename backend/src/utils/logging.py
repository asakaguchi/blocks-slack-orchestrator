"""ログ設定モジュール.

Google Cloud Loggingを使用したログ設定を行う。
"""

from __future__ import annotations

import logging
import sys

from google.cloud import logging as cloud_logging


def setup_logging(log_level: str = "INFO") -> None:
    """ログ設定を初期化する.

    Args:
        log_level: ログレベル（DEBUG, INFO, WARNING, ERROR, CRITICAL）
    """
    # ログレベルを設定
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    # ルートロガーを設定
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    # 既存のハンドラーをクリア
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    # Cloud Run環境ではGoogle Cloud Loggingを使用
    try:
        client = cloud_logging.Client()  # type: ignore[no-untyped-call]
        client.setup_logging(log_level=numeric_level)  # type: ignore[no-untyped-call]
        logging.info("Google Cloud Logging設定完了")
    except Exception:
        # ローカル開発環境ではコンソールハンドラーを使用
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(numeric_level)

        # フォーマッターを設定
        formatter = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        )
        console_handler.setFormatter(formatter)

        root_logger.addHandler(console_handler)
        logging.info("コンソールログ設定完了（ローカル環境）")
