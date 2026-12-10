import httpx
import json
from openai import AsyncOpenAI

from app.models.post import Post
from app.models.script import GeneratedScript
from app.models.theme import Theme

from app.core.config import OLLAMA_USERNAME, OLLAMA_PASSWORD, OLLAMA_BASE_URL, OLLAMA_MODEL

class OllamaService:
    """
    Ollamaを利用してラジオ原稿を生成するサービス。
    """

    BASE_URL = OLLAMA_BASE_URL
    MODEL = OLLAMA_MODEL

    def __init__(self) -> None:

        username = OLLAMA_USERNAME
        password = OLLAMA_PASSWORD

        http_client = httpx.AsyncClient(
            auth=httpx.BasicAuth(username, password),
            trust_env=False
        )

        self.client = AsyncOpenAI(
            base_url=self.BASE_URL,
            api_key="ollama",
            http_client=http_client,
        )

    async def generate_script(
        self,
        theme: Theme,
        posts: list[Post],
    ) -> GeneratedScript:

        prompt = self._build_prompt(
            theme=theme,
            posts=posts,
        )

        response = await self.client.chat.completions.create(
            model=self.MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "あなたは教育現場向けグループウェアの中に組み込まれるサポートAIです。"
                        "生徒一人一人に向けて、課題の提出状況やレポートやチャットの内容を分析し、結果を保存します。"
                        "他の生徒のデータとの比較をしても良いですが、回答に他の生徒の情報は含めないこと。"
                    ),
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
        )

        content = response.choices[0].message.content

        if not content:
            raise RuntimeError(
                "Ollamaから空のレスポンスが返されました"
            )

        content = content.strip()

        print("=== RAW OLLAMA RESPONSE ===")
        print(repr(content))
        print("===========================")

        try:
            data = json.loads(content)
            return GeneratedScript.model_validate(data)

        except json.JSONDecodeError:
            # 最初の { から最後の } までをJSONとして取り出す
            start = content.find("{")
            end = content.rfind("}")

            if start == -1 or end == -1 or end <= start:
                raise RuntimeError(
                    f"OllamaのレスポンスにJSONが見つかりませんでした: {content}"
                )

            json_content = content[start:end + 1]

            try:
                data = json.loads(json_content)
                return GeneratedScript.model_validate(data)

            except (json.JSONDecodeError, ValidationError) as error:
                raise RuntimeError(
                    f"OllamaのレスポンスをJSONとして解析できませんでした: "
                    f"{json_content}"
                ) from error

        except ValidationError as error:
            raise RuntimeError(
                f"生成されたJSONの形式が正しくありません: {content}"
            ) from error

    @staticmethod
    def _build_prompt(
        theme: Theme,
        posts: list[Post],
    ) -> str:
        posts_text = "\n".join(
            f"投稿者: {post.name}\n"
            f"内容: {post.postText}"
            for post in posts
        )

        return f"""
以下の情報をもとに、
今後に役立てそうな分析を生徒に伝えてください。

【課題の提出率】
{theme.themeText}

【直近のレポート】
{theme.description}

【他の生徒のデータ】
{posts_text}

【原稿作成上のルール】
- 投稿内容の意味を変えないこと。
- 投稿者が書いていない事実を追加しないこと。
- すべての投稿者名と投稿内容を適切に紹介すること。
- 投稿内容に対して適切なコメントをすること。
- 家族で聞くラジオとして自然で明るい進行にすること。
- オープニング、投稿紹介、まとめ・エンディングを含める
- 1投稿あたり300字程度のコメントをすること。

【原稿の形式に関するルール】
- radio_scriptは、そのまま音声合成に入力するための読み上げ原稿です。
- パーソナリティが実際に話す言葉だけを書いてください。
- 「MC」「パーソナリティ」などの話者名を付けないでください。
- 「SE」「BGM」「効果音」「オープニング」などの演出指示を書かないでください。
- 「（笑顔で）」「（明るい声で）」などの読み上げない指示を書かないでください。
- Markdown記法（**、#など）、コードフェンス、tool_callなどは絶対に出力しないでください。
- そのまま音声合成に渡して自然に読み上げられる文章だけを出力してください。

"""