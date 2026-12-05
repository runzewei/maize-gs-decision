"""Language selection for the web UI and user-facing agent replies."""
from __future__ import annotations

import re


def reply_language(text: str, ui_language: str = 'zh') -> str:
    """Follow the user's language when it is clear; otherwise use the UI setting."""
    chinese = len(re.findall(r'[\u3400-\u9fff]', text))
    english = len(re.findall(r'[A-Za-z]{2,}', text))
    if chinese >= 2:
        return 'zh'
    if english >= 2:
        return 'en'
    return ui_language if ui_language in {'zh', 'en'} else 'zh'


def tr(zh: str, en: str, language: str) -> str:
    return en if language == 'en' else zh
