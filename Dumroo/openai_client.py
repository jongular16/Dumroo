"""One authenticated request at a time. No API keys in files or command arguments."""
from getpass import getpass, GetPassWarning
from http.client import HTTPSConnection, HTTPException
import json
import os
import sys
import warnings


class ReviewError(Exception):
    """Message safe to display without request headers or raw response bodies."""


def read_key():
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key and sys.stdin.isatty():
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            try:
                key = getpass("OpenAI API key (hidden, this run only): ").strip()
            except (GetPassWarning, EOFError):
                pass
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise ReviewError("Set OPENAI_API_KEY or run in an interactive terminal with a fresh key.")
    return key


class OpenAI:
    def __init__(self):
        self.key = None

    def __call__(self, body):
        if self.key is None:
            self.key = read_key()
        conn = HTTPSConnection("api.openai.com", timeout=30)
        try:
            conn.request("POST", "/v1/responses", json.dumps(body).encode(),
                         {"Content-Type": "application/json", "Authorization": "Bearer " + self.key})
            response = conn.getresponse()
            if response.status != 200:
                hint = {401: "Check your API key.", 403: "Check project permissions.",
                        429: "Check API quota or rate limits."}.get(response.status, "Check API access.")
                if response.status == 429:
                    try:
                        code = json.load(response)["error"]["code"]
                    except (KeyError, ValueError, TypeError):
                        code = None
                    if code == "insufficient_quota":
                        hint = "Insufficient API quota. Check the project's credits and billing limits."
                    elif code == "rate_limit_exceeded":
                        hint = "API rate limit reached. Wait before resuming the cached run."
                raise ReviewError(f"OpenAI HTTP {response.status}. {hint}")
            data = json.load(response)
            if data["status"] != "completed":
                raise ReviewError("OpenAI returned an incomplete review.")
            texts = [part["text"] for item in data["output"] if item["type"] == "message"
                     for part in item["content"] if part["type"] == "output_text"]
            if len(texts) != 1:
                raise ReviewError("OpenAI did not return a single structured review.")
            return json.loads(texts[0])
        except (OSError, HTTPException):
            raise ReviewError("Unable to reach the OpenAI Responses API.") from None
        except (KeyError, ValueError, TypeError):
            raise ReviewError("Invalid OpenAI response.") from None
        finally:
            conn.close()
