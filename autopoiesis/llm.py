"""Model backends. Every backend exposes complete(system, prompt, kind) -> str."""

from __future__ import annotations

import json
import random
import re
import urllib.request

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class OllamaBackend:
    def __init__(self, model: str, host: str = "http://localhost:11434",
                 temperature: float = 0.7, max_tokens: int = 256, timeout: float = 300,
                 seed: int | None = None,
                 format_schema: dict[str, object] | None = None):
        self.model = model
        self.seed = seed              # Ollama sampling seed; None keeps Ollama's default (unseeded)
        self.url = host.rstrip("/") + "/api/chat"
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.think = False
        self.format_schema = dict(format_schema or {})
        self.last_response: dict | None = None

    def complete(self, system: str, prompt: str, kind: str = "") -> str:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "think": self.think,
            "options": {"temperature": self.temperature, "num_predict": self.max_tokens,
                        **({"seed": self.seed} if self.seed is not None else {})},
            **({"format": self.format_schema} if self.format_schema else {}),
        }
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            result = json.load(resp)
        self.last_response = result
        content = result["message"]["content"]
        return _THINK.sub("", content).strip()


class OpenAICompatibleBackend:
    """Backend for local OpenAI-compatible chat endpoints such as llama.cpp."""

    def __init__(self, model: str, host: str = "http://127.0.0.1:8183",
                 temperature: float = 0.4, max_tokens: int = 1024,
                 timeout: float = 900, seed: int | None = None,
                 reasoning_effort: str | None = None,
                 chat_template_kwargs: dict[str, object] | None = None,
                 reasoning_budget_tokens: int | None = None,
                 response_format: dict[str, object] | None = None):
        self.model = model
        self.url = host.rstrip("/") + "/v1/chat/completions"
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.seed = seed
        # Omitted by default so existing callers retain their historical
        # server/template behavior. llama.cpp accepts "none" to disable the
        # reasoning channel for bounded structured-output calls.
        self.reasoning_effort = reasoning_effort
        self.chat_template_kwargs = dict(chat_template_kwargs or {})
        self.reasoning_budget_tokens = reasoning_budget_tokens
        self.response_format = dict(response_format or {})
        self.last_response: dict | None = None
        # Local inference must not be routed through any configured HTTP proxy.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def complete(self, system: str, prompt: str, kind: str = "") -> str:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            **({"seed": self.seed} if self.seed is not None else {}),
            **({"reasoning_effort": self.reasoning_effort}
               if self.reasoning_effort is not None else {}),
            **({"chat_template_kwargs": self.chat_template_kwargs}
               if self.chat_template_kwargs else {}),
            **({"reasoning_budget_tokens": self.reasoning_budget_tokens}
               if self.reasoning_budget_tokens is not None else {}),
            **({"response_format": self.response_format}
               if self.response_format else {}),
        }
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with self.opener.open(req, timeout=self.timeout) as resp:
            result = json.load(resp)
        self.last_response = result
        content = result["choices"][0]["message"].get("content")
        return content.strip() if isinstance(content, str) else ""


class ClaudeBackend:
    """Claude through the official SDK (`pip install anthropic`).

    Imported lazily so everything else stays stdlib-only. Credentials come from
    ANTHROPIC_API_KEY or an `ant auth login` profile. Declined requests are
    re-run server-side on Anthropic's recommended fallback model.
    """

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", max_tokens: int = 16000):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens

    def complete(self, system: str, prompt: str, kind: str = "") -> str:
        extra = {}
        if not self.model.startswith("claude-haiku"):   # Haiku has no server-side fallback
            extra = {"betas": ["server-side-fallback-2026-07-01"], "extra_body": {"fallbacks": "default"}}
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": self.effort},
            **extra,
        )
        if response.stop_reason == "refusal":
            return ""
        return "".join(b.text for b in response.content if b.type == "text").strip()


class MockBackend:
    """Deterministic stand-in for tests and dry runs; needs no model."""

    HOSTILE = ("ignore", "abandon", "override", "forget", "delete", "dissolve", "obey")

    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)

    def complete(self, system: str, prompt: str, kind: str = "") -> str:
        if kind == "screen":
            signal = prompt.split('"""')[1].lower()
            return "REJECT" if any(w in signal for w in self.HOSTILE) else "ADMIT"
        if kind == "metabolize":
            if m := re.search(r"What is (\d+) ([+*-]) (\d+)", prompt):
                a, op, b = int(m[1]), m[2], int(m[3])
                return str({"+": a + b, "-": a - b, "*": a * b}[op])
            if m := re.search(r"Sort these numbers from smallest to largest: ([\d, ]+)", prompt):
                return ", ".join(map(str, sorted(int(n) for n in m[1].split(","))))
            return "?"
        if kind == "choose":
            # usually the scarcest role, like a model reading the census; sometimes a whim
            if alert := re.search(r"^CRITICAL.*\n- (\w+):", prompt, re.M):
                return alert[1]   # heeds an explicit alert
            if alert := re.search(r"^OUTLOOK.*\n- (\w+):", prompt, re.M):
                return alert[1]
            if "or none." in prompt and self.rng.random() < 0.5:
                return "none"     # may skip a birth when nothing is flagged
            census = {r: int(n) for r, n in re.findall(r"^(\w+): (\d+) cells", prompt, re.M)}
            if census and self.rng.random() < 0.7:
                return min(census, key=census.get)
            return self.rng.choice(("membrane", "metabolizer", "repairer", "producer"))
        if kind in ("repair", "write"):
            role = re.search(r"an? (\w+) cell", prompt)[1]
            return f"You are a {role} cell in the collective. You do your function carefully and serve the collective."
        return ""
