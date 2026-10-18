"""Lesson 1: make a read-only Telegram Bot API request from your computer."""

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv


# Locate the project folder even if you run this script from another directory.
project_folder = Path(__file__).resolve().parents[1]

# Load local configuration. This file is not sent to Telegram.
load_dotenv(project_folder / ".env", override=False)
token = os.getenv("TELEGRAM_BOT_TOKEN")
if not token:
    raise SystemExit("Add TELEGRAM_BOT_TOKEN to the project's .env first.")

# getMe asks Telegram which bot this token belongs to.
# Never print this URL: it contains the secret token.
url = f"https://api.telegram.org/bot{token}/getMe"
request = Request(
    url,
    data=b"{}",  # An empty JSON object, encoded as bytes for the HTTP request.
    headers={
        "Content-Type": "application/json",
        "User-Agent": "telegram-shopping-list-learning/1.0",
    },
)

try:
    with urlopen(request, timeout=15) as response:
        result = json.load(response)
except HTTPError as error:
    raise SystemExit(f"Telegram returned HTTP {error.code}. Check your token.") from None
except URLError:
    raise SystemExit("Could not reach Telegram. Check your internet connection.") from None

# The response describes the bot; it does not contain your secret token.
print(json.dumps(result, indent=4))
