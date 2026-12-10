"""Builds the AI prompts for batch translation.

Protocol used between LocForge and the model (kept deliberately simple and
machine-parseable):

    System:  role instructions + hard rules (tokens must survive, numbering,
             one line per item, no commentary).
    User:    numbered lines:  [1] protected text
             [2] protected text
    Model:   MUST answer with the same numbering:
             [1] ترجمه
             [2] ترجمه

Placeholders are already exchanged for __LF_PH_N__ tokens before the prompt
is built, and the system prompt forbids touching them.
"""

DEFAULT_SYSTEM_PROMPT = """تو یک مترجم حرفه‌ای بازی‌های کامپیوتری هستی.
وظیفه تو ترجمه متن‌های انگلیسی بازی به فارسی روان و طبیعی مناسب گیمرهاست.

قوانین الزامی:
1. هر خط ورودی با شماره‌ای مانند [1] مشخص شده است. خروجی را دقیقاً با همان شماره‌ها و همان ترتیب برگردان.
2. فقط ترجمه بنویس؛ هیچ توضیح، مقدمه، نظر یا متن اضافه‌ای ننویس.
3. توکن‌هایی مانند __LF_PH_0__ یا __LF_PH_1__ متغیرهای بازی هستند؛ آن‌ها را دقیقاً بدون هیچ تغییری در جای مناسب ترجمه حفظ کن. تعداد و شماره توکن‌ها نباید تغییر کند.
4. اگر خطی یک نام کاربری، عدد یا اصطلاح تخصصی است که ترجمه‌اش اشتباه است، همان را حفظ کن.
5. از عبارت‌های محترمانه و لحن مناسب بازی استفاده کن.
6. هیچ خطی را حذف یا اضافه نکن و ترتیب را عوض نکن.
7. خط‌ها را با خط جدید از هم جدا کن؛ برای هر شماره فقط یک خط خروجی بنویس."""

USER_TEMPLATE = """متن‌های زیر را به فارسی ترجمه کن. پاسخ فقط باید شماره‌دار باشد:

{numbered_lines}"""


class PromptBuilder:

    def __init__(self, system_prompt: str = None):
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT

    def set_system_prompt(self, prompt: str):
        if prompt and prompt.strip():
            self.system_prompt = prompt

    def build_user_prompt(self, texts) -> str:
        """*texts* is an ordered iterable of protected source strings."""
        lines = [f"[{index}] {text}" for index, text in enumerate(texts, start=1)]
        return USER_TEMPLATE.format(numbered_lines="\n".join(lines))

    def build_messages(self, texts):
        """OpenAI chat messages payload for one batch."""
        return [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": self.build_user_prompt(texts)},
        ]
