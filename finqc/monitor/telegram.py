"""Telegram push. The bot token and chat id come only from the environment:

    FINQC_TELEGRAM_TOKEN    bot token from @BotFather
    FINQC_TELEGRAM_CHAT_ID  the chat to send to

Without them, sending is skipped. The token is never printed or logged.
"""

from __future__ import annotations

import os
import time

import requests

LIMIT = 4096  # Telegram's maximum message length in characters.
RETRIES = 3


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Split on line boundaries into chunks of at most `limit` characters."""
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:  # A single overlong line is cut hard.
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            chunks.append(current)
            current = ""
        current += line
    if current:
        chunks.append(current)
    return [c for c in chunks if c.strip()]


def configured() -> bool:
    return bool(
        os.environ.get("FINQC_TELEGRAM_TOKEN")
        and os.environ.get("FINQC_TELEGRAM_CHAT_ID")
    )


def send(text: str, *, timeout: float = 20.0) -> bool:
    """Send `text` (plain text, split as needed). Returns False when not configured."""
    token = os.environ.get("FINQC_TELEGRAM_TOKEN")
    chat = os.environ.get("FINQC_TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("未配置推送（FINQC_TELEGRAM_TOKEN / FINQC_TELEGRAM_CHAT_ID），跳过")
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for chunk in split(text):
        for attempt in range(1, RETRIES + 1):
            try:
                response = requests.post(
                    url,
                    data={
                        "chat_id": chat,
                        "text": chunk,
                        "disable_web_page_preview": "true",
                    },
                    timeout=timeout,
                )
                if response.ok:
                    break
                error = f"HTTP {response.status_code}"
            except requests.RequestException as exc:
                # Report only the exception type: its message can contain the URL and token.
                error = type(exc).__name__
            if attempt == RETRIES:
                raise RuntimeError(f"Telegram 推送失败：{error}")
            time.sleep(2**attempt)
    return True
