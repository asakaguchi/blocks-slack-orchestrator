"""Slack署名検証モジュール.

Slackからのリクエストの署名を検証し、正当性を確認する。
"""

from __future__ import annotations

import hashlib
import hmac
import time


class SlackSignatureVerifier:
    """Slack署名検証クラス."""

    def __init__(self, signing_secret: str) -> None:
        """初期化.

        Args:
            signing_secret: Slack署名検証用シークレット
        """
        self.signing_secret = signing_secret.encode("utf-8")

    def verify(
        self,
        timestamp: str,
        body: bytes,
        signature: str,
    ) -> bool:
        """Slack署名を検証する.

        Args:
            timestamp: X-Slack-Request-Timestampヘッダーの値
            body: リクエストボディ（生バイト）
            signature: X-Slack-Signatureヘッダーの値

        Returns:
            bool: 署名が正当な場合True、そうでない場合False

        Raises:
            ValueError: タイムスタンプが古すぎる場合
        """
        # タイムスタンプの検証（リプレイ攻撃対策）
        request_timestamp = int(timestamp)
        current_timestamp = int(time.time())
        if abs(current_timestamp - request_timestamp) > 60 * 5:
            raise ValueError("リクエストのタイムスタンプが古すぎます")

        # 署名の生成
        sig_basestring = f"v0:{timestamp}:".encode() + body
        expected_signature = (
            "v0="
            + hmac.new(
                self.signing_secret,
                sig_basestring,
                hashlib.sha256,
            ).hexdigest()
        )

        # 署名の比較
        return hmac.compare_digest(expected_signature, signature)
