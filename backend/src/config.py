"""設定管理モジュール.

環境変数からアプリケーション設定を読み込む。
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """アプリケーション設定.

    環境変数から設定を読み込み、Pydanticで検証する。
    """

    # Slack設定
    slack_signing_secret: str = Field(
        ...,
        description="Slack署名検証用シークレット",
    )
    slack_bot_token: str = Field(
        ...,
        description="Slack Botトークン",
    )

    # MCP Server設定
    mcp_endpoint: str = Field(
        ...,
        description="MCPサーバーのエンドポイントURL",
    )
    mcp_bearer_token: str | None = Field(
        None,
        description="MCP認証用Bearerトークン（オプション）",
    )

    # Google Cloud / Vertex AI設定
    vertex_project_id: str = Field(
        ...,
        description="Google CloudプロジェクトID",
    )
    vertex_location: str = Field(
        default="asia-northeast1",
        description="Vertex AIのロケーション",
    )
    vertex_model_id_front: str = Field(
        default="gemini-2.0-flash-exp",
        description="前段LLMモデルID",
    )
    vertex_model_id_back: str = Field(
        default="gemini-2.0-flash-exp",
        description="後段LLMモデルID",
    )

    # アプリケーション設定
    log_level: str = Field(
        default="INFO",
        description="ログレベル",
    )
    port: int = Field(
        default=8080,
        description="アプリケーションのポート番号（Cloud Runはデフォルト8080）",
    )

    # CORS設定
    cors_origins: str = Field(
        default='["http://localhost:3000"]',
        description="CORS許可オリジン（JSON配列またはカンマ区切り）",
    )

    class Config:
        """Pydantic設定."""

        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


@lru_cache
def get_settings() -> Settings:
    """設定をシングルトンとして取得する.

    Returns:
        Settings: アプリケーション設定
    """
    return Settings()  # type: ignore[call-arg]
