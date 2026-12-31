"""Server-side messages in the three UI languages, and the error type that carries them."""

from __future__ import annotations

LANGS = ("zh", "en", "ja")
DEFAULT_LANG = "zh"

MESSAGES: dict[str, dict[str, str]] = {
    "empty_query": {"zh": "请输入要查询的内容", "en": "Please enter something to look up", "ja": "検索する語を入力してください"},
    "empty_text": {"zh": "请输入句子", "en": "Please enter a sentence", "ja": "文を入力してください"},
    "group_not_found": {"zh": "分组不存在，请刷新后重新选择", "en": "Group not found. Reload and select another group.", "ja": "グループがありません。再読み込みしてください。"},
    "group_name_required": {"zh": "分组名不能为空", "en": "Group name is required", "ja": "グループ名を入力してください"},
    "not_found": {"zh": "未找到", "en": "Not found", "ja": "見つかりません"},
    "dict_not_ready": {"zh": "词典尚未加载完成", "en": "Dictionary is not ready yet", "ja": "辞書はまだ読み込み中です"},
    "sound_not_found": {"zh": "没有找到发音文件", "en": "Sound file not found", "ja": "音声ファイルが見つかりません"},
    "audio_unconvertible": {"zh": "无法转换发音（服务器缺少 ffmpeg？）", "en": "Cannot convert audio (is ffmpeg installed?)",
                            "ja": "音声を変換できません（ffmpeg がありません？）"},
    "font_not_found": {"zh": "字体不存在", "en": "Font not found", "ja": "フォントが見つかりません"},
    "internal_error": {"zh": "服务器内部错误", "en": "Internal server error", "ja": "サーバー内部エラー"},
    "unauthorized": {"zh": "需要登录", "en": "Authentication required", "ja": "認証が必要です"},
    # LLM
    "llm_not_configured": {"zh": "尚未配置大模型 API（设置 → AI 大模型）", "en": "No AI model configured (Settings → AI model)",
                           "ja": "AI モデルが未設定です（設定 → AI モデル）"},
    "llm_no_sdk": {"zh": "服务器未安装 anthropic 库，请运行 pip install anthropic", "en": "The anthropic package is not installed (pip install anthropic)",
                   "ja": "anthropic パッケージが未インストールです（pip install anthropic）"},
    "llm_bad_key": {"zh": "API Key 无效", "en": "Invalid API key", "ja": "API キーが無効です"},
    "llm_forbidden": {"zh": "API Key 没有访问该模型的权限", "en": "This API key cannot access the model", "ja": "この API キーではモデルにアクセスできません"},
    "llm_model_not_found": {"zh": "模型不存在：{model}", "en": "Model not found: {model}", "ja": "モデルが存在しません：{model}"},
    "llm_rate_limited": {"zh": "请求过于频繁，请稍后再试", "en": "Rate limited, please try again later", "ja": "リクエストが多すぎます。しばらくしてから再試行してください"},
    "llm_api_error": {"zh": "API 错误 {status}：{message}", "en": "API error {status}: {message}", "ja": "API エラー {status}：{message}"},
    "llm_connect_failed": {"zh": "无法连接 API：{detail}", "en": "Cannot reach the API: {detail}", "ja": "API に接続できません：{detail}"},
    "llm_refused": {"zh": "模型拒绝了这个请求", "en": "The model declined this request", "ja": "モデルがこのリクエストを拒否しました"},
    "llm_truncated": {"zh": "输出被截断，请缩短句子", "en": "Output was truncated, please shorten the sentence", "ja": "出力が途中で切れました。文を短くしてください"},
    "llm_need_base_url": {"zh": "请在设置中填写 API 地址（例如 https://api.deepseek.com）",
                          "en": "Please set the API URL in settings (e.g. https://api.deepseek.com)",
                          "ja": "設定で API の URL を入力してください（例：https://api.deepseek.com）"},
    "llm_bad_response": {"zh": "模型返回的内容无法解析", "en": "Could not parse the model response", "ja": "モデルの応答を解析できません"},
    "llm_failed": {"zh": "AI 分析失败：{detail}", "en": "AI analysis failed: {detail}", "ja": "AI 分析に失敗しました：{detail}"},
}


def pick_lang(header: str | None) -> str:
    """X-Lang ("en") or Accept-Language ("ja-JP,ja;q=0.9,...") -> one of LANGS."""
    if not header:
        return DEFAULT_LANG
    for part in header.split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            return code
    return DEFAULT_LANG


def translate(key: str, lang: str = DEFAULT_LANG, **params) -> str:
    entry = MESSAGES.get(key)
    if not entry:
        return key
    text = entry.get(lang) or entry[DEFAULT_LANG]
    try:
        return text.format(**params)
    except (KeyError, IndexError):
        return text


class ApiError(Exception):
    """An error with an HTTP status and a translatable message key."""

    def __init__(self, http_status: int, key: str, **params):
        super().__init__(key)
        self.status = http_status
        self.key = key
        self.params = params
