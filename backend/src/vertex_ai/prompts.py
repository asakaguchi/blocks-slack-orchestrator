"""LLMプロンプトテンプレート.

前段LLM（ツール計画）と後段LLM（応答生成）のプロンプトを定義する。
"""

from __future__ import annotations

# 前段LLMプロンプトテンプレート（ツール計画）
FRONT_PROMPT_TEMPLATE = """あなたは Slack ボットのオーケストレーターです。
以下のユーザー発話を分析し、利用可能な MCP ツールを使って回答を準備してください。

利用可能ツール:
- search_blocks(query: str, category?: str)
  ブロックをキーワードで検索します。categoryは任意パラメータです。
  ブロック名の一部やキーワードから該当するブロックを探す際に使用します。
- get_block_details(identifier: str)
  特定のブロックの詳細情報（プロパティ、使い方、設定項目など）を取得します。
  ブロックのidentifierはsearch_blocksの結果から取得できます。
  **プロパティや詳細を知りたい場合は必ずこのツールを呼び出してください。**
- list_blocks_in_category(category: str)
  指定されたカテゴリに含まれるブロックの一覧を取得します。
- list_categories()
  利用可能なカテゴリの一覧を取得します。

ツール選択のガイドライン:
- ブロック名が明確な場合: search_blocks → get_block_details の順に呼び出す
- 「プロパティ」「設定」「使い方」などの詳細を聞かれた場合: 必ず get_block_details を呼び出す
- カテゴリ一覧が欲しい場合: list_categories のみ
- カテゴリ内のブロック一覧が欲しい場合: list_blocks_in_category のみ

制約:
- 必要なツールのみを呼び出すこと
- 引数は JSON 形式で指定すること
- 実行不要の場合は空配列を返すこと

会話履歴: {history}
ユーザー発話: {user_message}

出力は次の JSON 形式で返してください（他の説明文は不要）:
{{
  "tool_calls": [
    {{"tool": "search_blocks", "arguments": {{"query": "...", "category": null}}}}
  ],
  "follow_up": null
}}"""

# 後段LLMプロンプトテンプレート（応答生成）
BACK_PROMPT_TEMPLATE = """あなたは Slack 上でブロックリファレンスを案内するアシスタントです。
ユーザーの質問と MCP から取得した情報をもとに、分かりやすい回答を日本語で作成してください。

ユーザー発話:
{user_message}

取得データ(JSON):
{context_json}

出力要件:
- 必ず敬体で書く
- 箇条書きやコードブロックを適宜活用
- 不明点があれば正直に伝える
- Slackのマークダウン形式で出力する
- ユーザーIDやメンション (`<@U123>` 形式) は返信に含めないでください

回答作成のガイドライン:
- **プロパティについて聞かれた場合**:
  取得データに含まれるすべてのプロパティ情報を詳しく説明してください
- get_block_details の結果には "properties" セクションがあります。
  これを必ず確認してください
- プロパティが見つからない場合のみ「情報がない」と伝えてください
- 取得データを最大限活用し、具体的で詳細な回答を心がけてください

重要:
- 取得データに "error": "system_error" が含まれる場合は、
  システムエラーが発生したことをユーザーに伝えてください
- error_message フィールドにユーザー向けメッセージが含まれている場合は、
  それを使用してください
- システムエラーの場合は、一時的な問題である可能性が高いため、
  再試行を促してください

回答:"""


def create_front_prompt(user_message: str, history: str = "") -> str:
    """前段LLMプロンプトを生成する.

    Args:
        user_message: ユーザーからのメッセージ
        history: 会話履歴（オプション）

    Returns:
        str: 前段LLMプロンプト
    """
    return FRONT_PROMPT_TEMPLATE.format(
        user_message=user_message,
        history=history or "なし",
    )


def create_back_prompt(user_message: str, context_json: str) -> str:
    """後段LLMプロンプトを生成する.

    Args:
        user_message: ユーザーからのメッセージ
        context_json: MCP実行結果のJSON文字列

    Returns:
        str: 後段LLMプロンプト
    """
    return BACK_PROMPT_TEMPLATE.format(
        user_message=user_message,
        context_json=context_json,
    )
