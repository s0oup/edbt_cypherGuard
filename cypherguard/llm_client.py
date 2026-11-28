"""Chat client factory.

The pipeline always calls `client.chat.completions.create(model=..., messages=[...],
temperature=..., timeout=...)` and reads `resp.choices[0].message.content`.
Non-Claude models use `openai.OpenAI` directly; `claude-*` models go through a
thin adapter onto the Anthropic Messages API. Embeddings always use OpenAI.
"""
from types import SimpleNamespace

# Anthropic only caches a prompt prefix of at least ~1024 tokens.
MIN_CACHEABLE_CHARS = 4500


def is_anthropic_model(model: str) -> bool:
    return bool(model) and model.lower().startswith("claude")


class _AnthropicChatCompletions:
    def __init__(self, anthropic_client, default_max_tokens=4096, prompt_cache=True):
        self._client = anthropic_client
        self._default_max_tokens = default_max_tokens
        self._prompt_cache = prompt_cache

    def create(self, model, messages, temperature=0.0, timeout=None, max_tokens=None, **_):
        # Anthropic takes system text as a top-level parameter. When the first
        # system message is long enough it gets a cache breakpoint; the text sent
        # is the same as joining all system messages with "\n\n".
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        convo = [{"role": m["role"], "content": m["content"]}
                 for m in messages if m.get("role") != "system"]
        client = self._client.with_options(timeout=timeout) if timeout is not None else self._client
        kwargs = dict(model=model, messages=convo, temperature=temperature,
                      max_tokens=max_tokens or self._default_max_tokens)
        if system_parts:
            if self._prompt_cache and len(system_parts[0]) >= MIN_CACHEABLE_CHARS:
                blocks = [{"type": "text", "text": system_parts[0],
                           "cache_control": {"type": "ephemeral"}}]
                blocks += [{"type": "text", "text": p} for p in system_parts[1:]]
                kwargs["system"] = blocks
            else:
                kwargs["system"] = "\n\n".join(system_parts)
        resp = client.messages.create(**kwargs)
        text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


class _AnthropicChatClient:
    def __init__(self, api_key, base_url=None, default_max_tokens=4096, prompt_cache=True):
        import anthropic
        kwargs = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self.chat = SimpleNamespace(completions=_AnthropicChatCompletions(
            anthropic.Anthropic(**kwargs), default_max_tokens, prompt_cache))


def make_chat_client(api_key, base_url=None, model="", max_tokens=4096, prompt_cache=True):
    if is_anthropic_model(model):
        return _AnthropicChatClient(api_key, base_url=base_url or None,
                                    default_max_tokens=max_tokens, prompt_cache=prompt_cache)
    from openai import OpenAI
    return OpenAI(api_key=api_key, base_url=base_url)
