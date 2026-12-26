"""One JSON request to DeepSeek, shared by the features that can optionally use it."""
from __future__ import annotations

import http.client
import json
import urllib.request

from app.config import Settings


class AIProviderError(RuntimeError):
    pass


def request_json(
    system: str, user: str, settings: Settings, *, schema: dict | None = None, timeout: float | None = None,
    model: str | None = None,
) -> dict:
    """The JSON object the model replies with. Raises AIProviderError for anything else."""
    if not settings.deepseek_api_key:
        raise AIProviderError("DeepSeek API key is not configured.")

    payload = {
        "model": model or settings.deepseek_model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"} if schema is None else {
            "type": "json_schema", "json_schema": {"name": "answer", "schema": schema},
        },
        # Every caller needs one small JSON object; bound output and avoid reasoning latency.
        "max_tokens": 1024,
        "thinking": {"type": "disabled"},
        "temperature": 0,
    }
    request = urllib.request.Request(
        url=f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {settings.deepseek_api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout if timeout is not None else settings.ai_timeout_seconds) as response:
            body = json.loads(response.read().decode("utf-8"))
    # Dropped connections and truncated bodies raise outside urllib's URLError.
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise AIProviderError("DeepSeek request failed.") from exc

    try:
        reply = json.loads(body["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise AIProviderError("DeepSeek returned an invalid JSON payload.") from exc

    if not isinstance(reply, dict):
        raise AIProviderError("DeepSeek payload was not a JSON object.")
    return reply
