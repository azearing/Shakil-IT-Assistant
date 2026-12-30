"""Multi-provider AI router: OpenAI-compatible endpoints, retry with backoff,
automatic fallback on 429/5xx/timeouts, and per-provider token tracking.
API keys are read from environment variables named in providers.json, never stored in the file."""
import json
import os
import random
import time
from dataclasses import dataclass

import httpx

RETRYABLE = {429, 500, 502, 503}


@dataclass
class Provider:
    name: str
    base_url: str
    model: str
    api_key_env: str
    tier: str = "free"        # "free" or "premium"
    priority: int = 100       # lower number is tried first
    cooldown_until: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0


class ModelRouter:
    def __init__(self, providers, tiers=("free",), max_retries=3, base_delay=1.0):
        self.providers = sorted(providers, key=lambda p: p.priority)
        self.tiers = set(tiers)
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.http = httpx.Client(timeout=60)

    @classmethod
    def from_json(cls, path, **kwargs):
        with open(path, encoding="utf-8") as f:
            return cls([Provider(**p) for p in json.load(f)], **kwargs)

    def _usable(self):
        now = time.time()
        return [p for p in self.providers
                if p.tier in self.tiers
                and p.cooldown_until <= now
                and os.getenv(p.api_key_env)]

    def chat(self, messages):
        errors = []
        for p in self._usable():
            key = os.getenv(p.api_key_env)
            for attempt in range(self.max_retries):
                try:
                    r = self.http.post(
                        f"{p.base_url.rstrip('/')}/chat/completions",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"model": p.model, "messages": messages},
                    )
                    status = r.status_code
                except httpx.TransportError:
                    status = "timeout"

                if status == 200:
                    body = r.json()
                    usage = body.get("usage", {})
                    p.prompt_tokens += usage.get("prompt_tokens", 0)
                    p.completion_tokens += usage.get("completion_tokens", 0)
                    return {"provider": p.name, "model": p.model,
                            "text": body["choices"][0]["message"]["content"]}

                errors.append(f"{p.name}: {status}")
                if status in RETRYABLE or status == "timeout":
                    time.sleep(self.base_delay * 2 ** attempt + random.uniform(0, 0.5))
                    continue
                # 401/400 etc. will not fix themselves on retry: skip this provider for 10 minutes.
                p.cooldown_until = time.time() + 600
                break
            else:
                # Retries exhausted on a retryable error: rest this provider for one minute.
                p.cooldown_until = time.time() + 60

        raise RuntimeError("No provider could answer. " + "; ".join(errors[-5:]))

    def status(self):
        now = time.time()
        return [{"name": p.name, "model": p.model, "tier": p.tier,
                 "available": p.cooldown_until <= now and bool(os.getenv(p.api_key_env)),
                 "tokens_used": p.prompt_tokens + p.completion_tokens}
                for p in self.providers]
