# Slack連携MCPアシスタント: アーキテクチャ概要

## 目的
Slack ワークスペースでの自然言語問い合わせに対し、MCP サーバー（blocks-reference-mcp）から得た情報を元に回答する自動応答システムを構築する。

## ステークホルダー
- **エンドユーザー**: Slack 上でブロック情報を検索・参照したいメンバー
- **運用者**: Slack App・Cloud Run サービス・Vertex AI を管理するチーム
- **開発者**: 本仕様に基づいて実装を行う AI コーディングエージェント

## システム構成
```
Slack App → Cloud Run Bot Service → Vertex AI LLM (前段)
                                  ↘ MCP Server (blocks-reference-mcp)
                                   ↘ Vertex AI LLM (後段)
```

### コンポーネント概要
1. **Slack App (Bot User)**
   - Events API: `app_mention`、必要なら Slash コマンド
   - OAuth スコープ: `chat:write`, `app_mentions:read`, `channels:history` 等
2. **Cloud Run Bot Service**
   - Python FastAPI or Node.js Express を想定
   - Slack 署名検証、LLM 呼び出し、MCP 呼び出し、レスポンス生成を担当
3. **Vertex AI LLM**
   - モデル候補: `gemma-7b-instruct`, `gemma2-9b-it`, `gpt-oss-8b`
   - 前段: ユーザー意図解析＋MCP ツール呼び出し JSON 生成
   - 後段: MCP 結果から自然言語応答生成
4. **MCP Server (Cloud Run)**
   - 既存 `blocks-reference-mcp` デプロイを利用（Bearer 認証または匿名モード）
5. **サービスアカウント / 認証**
   - Cloud Run では専用サービスアカウント (例: `slack-bot-mcp-assistant@…`) を実行アイデンティティとして設定
   - Secret Manager・Vertex AI へアクセスするため、`roles/secretmanager.secretAccessor` と `roles/aiplatform.user` を付与
   - アプリケーションコードは ADC（Application Default Credentials）で認証を行い、鍵ファイルは使用しない

## データフロー
1. Slack メンション受信 → Cloud Run へ POST
2. Bot Service:
   1. 入力正規化・文脈保持（必要なら会話履歴管理）
   2. Vertex AI（前段）にプロンプト送信 → MCP ツール呼び出し指示(JSON)
   3. 指示を検証 → MCP に対してJSON-RPC 2.0形式で `initialize`メソッド呼び出し → `tools/call`メソッド実行
   4. MCP 結果を整形 → Vertex AI（後段）に渡して最終応答生成
   5. Slack へ返信（Block Kit or プレーンテキスト）
3. ログ・メトリクスを Cloud Logging / Error Reporting に送信

### MCP通信詳細
- プロトコル: JSON-RPC 2.0 over Server-Sent Events (SSE)
- エンドポイント: `POST /mcp/`（単一エンドポイント）
- 必須ヘッダー: `Content-Type: application/json`, `Accept: application/json, text/event-stream`
- セッション管理: 初期化後のリクエストには `mcp-session-id` ヘッダーを含める

## 非機能要件
- **応答時間**: 10 秒以内（必要に応じて Slack の delayed response を利用）
- **スケーラビリティ**: Cloud Run `min-instances=1`, `max-instances` は負荷想定に応じて設定
- **信頼性**: MCP 呼び出し失敗時にユーザーへ再試行案内。バックエンドは Vertex AI・MCP いずれの API もリトライ制御を実装
- **セッション分離**: 同一コンテナ内で複数リクエストが並行実行されるため、MCP セッション ID や Vertex AI クライアントはリクエスト単位で管理し、グローバル状態を共有しない
- **セキュリティ**: Slack 署名検証、MCP への Bearer トークン管理は Secret Manager に保管
- **ランタイム**: Cloud Run の `PORT` 環境変数（デフォルト 8080）で起動。アプリコード・ヘルスチェック・Dockerfile はポート番号をハードコードしない

## 今後の拡張
- 会話履歴に基づくフォローアップ質問対応
- 追加 MCP ツール（フロー生成等）との連携
- 応答テンプレートの国際化
