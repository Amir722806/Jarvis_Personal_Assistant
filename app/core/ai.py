"""Asks the local AI model for a filled-in form (JSON) instead of free text. The agents use it."""

import json

import httpx


class AgentError(Exception):
    """An agent could not finish. The message is safe to show to the user."""


def text_list(count: int, most: int = 80) -> dict:
    """The shape of a list with exactly `count` texts of at most `most` letters."""
    return {"type": "array", "items": text(most), "minItems": count, "maxItems": count}


def form(**fields: dict) -> dict:
    """The shape of a form in which every field must be filled in."""
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def text(most: int) -> dict:
    """A text of at most `most` letters. Without a limit a small model sometimes never stops."""
    return {"type": "string", "maxLength": most}


def english(most: int) -> dict:
    """English text only, for titles and search words."""
    return {"type": "string", "pattern": f'^[A-Za-z0-9][A-Za-z0-9 ,.:!?&+#()\'-]{{1,{most}}}$'}


def speech(most: int, language: str) -> dict:
    """Words to say aloud. Only these letters and signs are possible: the model sometimes slips into Hindi or
    Russian letters, or reads code aloud. Urdu must begin with an Urdu letter, or it drifts into English."""
    first, letters = ("[\u0620-\u06ff]", "\u0600-\u06ff") if language == "Urdu" else ("[A-Za-z]", "")
    return {"type": "string", "pattern": f"^{first}[{letters}A-Za-z0-9 ,.:!?'+%-]{{15,{most}}}$"}


def whole_sentences(text: str) -> str:
    """Drop a last sentence that was cut off by the length limit."""
    text = " ".join(text.split())
    end = max(text.rfind(sign) for sign in ".!?۔؟")
    return text[:end + 1] if end > len(text) / 3 else text


# How to write in each language, with examples from an unrelated video so that they are not copied.
# Urdu is written in Urdu letters: the model writes broken sentences in Roman Urdu.
WRITE_IN = {
    "Urdu": """simple spoken Urdu, in Urdu letters, with easy everyday words that people in Pakistan and in India both use. Technical words stay in English (variable, value, array, function). No difficult Arabic or Persian words. Call the viewer آپ, never تو or تم. The style:
- کبھی سوچا ہے کہ چائے ٹھنڈی کیوں ہو جاتی ہے؟ آج اس کی وجہ دیکھتے ہیں۔
- پانی گرم ہوتا ہے تو اس کے ذرے تیز چلنے لگتے ہیں۔ اسی لیے بھاپ بنتی ہے۔
- اب آپ کی باری ہے۔ ویڈیو روکیں اور خود کوشش کریں۔""",
    "English": """simple spoken English. The style:
- Ever wondered why tea gets cold? Let's find out.
- When water gets hot, its particles move faster. That is why it turns into steam.""",
}


def ask_json(client: httpx.Client, system: str, prompt: str, shape: dict, max_tokens: int) -> dict:
    """Ask once, and once more if the answer was cut off. The engine only lets the model write text that
    fits `shape`, so even a small model gives a usable answer."""
    request = {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "max_tokens": max_tokens, "temperature": 0.4,
        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": shape}},
    }
    for _ in range(2):
        try:
            response = client.post("/v1/chat/completions", json=request)
            response.raise_for_status()
            answer = json.loads(response.json()["choices"][0]["message"]["content"])
        except httpx.HTTPError as error:
            raise AgentError("The AI engine is not answering. Restart JARVIS.") from error
        except (ValueError, KeyError, TypeError):
            continue  # Cut off in the middle, so it is not complete JSON.
        if isinstance(answer, dict) and all(name in answer for name in shape["required"]):
            return answer
    raise AgentError("The AI model did not give a complete answer. Please try again.")
