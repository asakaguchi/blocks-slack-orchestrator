# LLM プロンプト & ワークフロー仕様

## 1. 目的
Slack ボットが Vertex AI LLM を利用して、ユーザー入力から適切な MCP ツール実行と応答生成を行うためのプロンプト設計・対話フローを定義する。

## 2. ワークフロー概要
```
[ユーザー入力]
   ↓
[前段 LLM: ツール計画]
   ↓ (tool_calls JSON)
[MCP 実行] → search_blocks実行時は自動的にget_block_detailsも実行
   ↓ (整形レスポンス)
[後段 LLM: 応答生成]
   ↓
[Slack 返信]
```

**注**: search_blocksが実行された場合、ワークフロー層で自動的に最初の結果に対して
get_block_detailsを呼び出し、詳細情報を補完します（DETAIL_FANOUT_LIMIT=1）。

## 3. 前段 LLM プロンプト設計
### 入力テンプレート案
```
あなたは Slack ボットのオーケストレーターです。以下のユーザー発話を分析し、利用可能な MCP ツールを使って回答を準備してください。

利用可能ツール:
- search_blocks(query: str, category?: str)
- get_block_details(identifier: str)
- list_blocks_in_category(category: str)
- list_categories()

制約:
- 必要なツールのみを呼び出すこと
- 引数は JSON 形式で指定すること
- 実行不要の場合は空配列を返すこと

会話履歴: {{history}}
ユーザー発話: {{user_message}}

出力は次の JSON 形式:
{
  "tool_calls": [
    {"tool": "search_blocks", "arguments": {"query": "...", "category": null}}
  ],
  "follow_up": null
}
```

### バリデーション
- `tool_calls` が配列であること
- 各 `tool` が許可リストに含まれること
- `arguments` の必須キーが存在すること
- 不要なキー・不正な型が含まれる場合は前段で検出し、MCP を呼び出さずフォールバック応答を返す

## 4. MCP レスポンス整形ポリシー
- `search_blocks` → `[{identifier, title, category, overview}]` の上位 5 件に絞る
- `get_block_details` → 以下のフィールドを抽出:
  - 基本情報: `identifier`, `title`, `category`, `overview`
  - プロパティ情報: `properties`, `properties_count`, `usage_examples`
  - その他: `sections`, `full_content`
- `list_blocks_in_category` → 10 件まで表示
- `list_categories` → 全件
- 各結果を `context` 配列にまとめ、ツール名・引数・データ件数・エラー要約を保持した JSON を生成
- `context.summary` にツール実行数・エラー数・リトライ回数を集約し、後段 LLM や監視で利用できるようにする
- **自動補完**: `search_blocks` 実行時、最初の結果に対して自動的に `get_block_details` を呼び出し、詳細情報を補完する（上限: DETAIL_FANOUT_LIMIT=1）

## 5. 後段 LLM プロンプト設計
### 入力テンプレート案
```
あなたは Slack 上でブロックリファレンスを案内するアシスタントです。
ユーザーの質問と MCP から取得した情報をもとに、分かりやすい回答を日本語で作成してください。

ユーザー発話:
{{user_message}}

取得データ(JSON):
{{context_json}}

出力要件:
- 必ず敬体で書く
- 箇条書きやコードブロックを適宜活用
- 不明点があれば正直に伝える
- `context` 内にエラーが含まれる場合は状況説明と再試行案内を盛り込む
- ユーザーIDやメンション (`<@U123>` 形式) は返信に含めないこと
```

### 追加ルール
- MCP から結果が空の場合: 「該当ブロックが見つからない」旨を返す
- 複数ツール結果がある場合: `search_blocks` → `get_block_details` の順でまとめる
- エラーが継続する場合はサポート窓口や再試行手順を案内する

## 6. エラーハンドリングフロー
1. MCP 呼び出しでエラー → 後段 LLM にエラー情報を渡し、ユーザー向けエラーメッセージを生成
2. LLM からの JSON が不正 → 固定のフォールバックメッセージ（「うまく解釈できませんでした」）と再質問例を返しつつログ保存
3. Slack への返信失敗 → リトライし、失敗時は管理者チャンネルへ通知
4. 連続でエラーが発生した場合は `context.summary` を更新し、閾値超過で管理者通知やサーキットブレーカーを検討

## 7. 会話履歴管理 (オプション)
- 直近 N 件を保持し、前段 LLM へ渡すことでフォローアップ質問に対応
- 永続化ストア（Firestore 等）の採用可否は今後検討

## 8. テスト観点
- 代表的な問い合わせ:
  - 「割当て最適化（分量固定タイプ）の使い道は？」
  - 「BigQuery カテゴリーのブロック一覧が知りたい」
  - 「sql ブロックのプロパティを詳しく教えて」
- LLM 出力 JSON の schema 検証（単体テスト）
- MCP レスポンス整形 → 後段 LLM プロンプトの統合テスト
