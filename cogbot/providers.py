"""Provider-specific HTTP transport. Secrets are headers, never query parameters."""
import json
import os
import socket
import urllib.request
import urllib.error
from http.client import HTTPException

from .streaming import assemble
from .credentials import Keys

PROVIDERS = {
    "ollama": ("http://127.0.0.1:11434/v1", None),
    "local": ("http://127.0.0.1:1234/v1", None),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "anthropic": ("https://api.anthropic.com", "ANTHROPIC_API_KEY"),
    "deepseek": ("https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}


def route(provider, port=None, keys=None):
    endpoint, env = PROVIDERS[provider]
    if port is not None:
        if env or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Use a port from 1 to 65535 only for local models.")
        endpoint = f"http://127.0.0.1:{port}/v1"
    key, _ = (keys or Keys()).get(provider, env)
    if not key:
        raise ValueError(f"Use /key {provider} or set {env} in your shell.")
    if not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError(f"Invalid key format for {provider}.")
    return endpoint, key


class Unavailable(RuntimeError):
    """Transient provider outage. Eligible for explicitly configured fallback."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("Refused provider redirect.")


class OutputLimit(RuntimeError):
    """The provider cut off an incomplete answer at the token limit."""


class ProviderTimeout(Unavailable):
    """A connected model may need more time to produce its first result."""


def request_timeout(base, path, body):
    if body is None or path == "/api/show":
        return 20
    if base.startswith("http://127.0.0.1:") and path == "/chat/completions":
        raw = os.environ.get("COGBOT_LOCAL_TIMEOUT", "600")
        if not (raw.isascii() and raw.isdigit() and len(raw) <= 4 and 1 <= int(raw) <= 3600):
            raise ValueError("COGBOT_LOCAL_TIMEOUT must be 1 to 3600 seconds.")
        return int(raw)
    return 120


def exchange(base, key, path, body=None, *, claude=False, emit=None, meter=None):
    headers = {"Content-Type": "application/json"}
    if claude:
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    else:
        headers["Authorization"] = "Bearer " + key
    if emit is not None:
        body = dict(body, stream=True)
        if not claude:
            body["stream_options"] = {"include_usage": True}
        headers["Accept"] = "text/event-stream, application/json"
    req = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), headers)
    handlers = [NoRedirect()]
    if base.startswith("http://127.0.0.1:"):
        handlers.append(urllib.request.ProxyHandler({}))
    timeout = request_timeout(base, path, body)
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=timeout) as response:
            if emit is not None and response.headers.get_content_type() == "text/event-stream":
                data = assemble(response, emit, claude)
            else:
                data = json.loads(response.read(12_000_000))
            if not isinstance(data, dict) or data.get("error"):
                raise RuntimeError("Provider returned an error. Check model and API access.")
            if meter:
                meter.portable(body, data)
            return data
    except urllib.error.HTTPError as exc:
        exc.close()
        hint = {
            401: "Check the API key with /settings.", 403: "Check model and project permissions.",
            429: "Check usage limits or retry later.", 404: "Check the model ID or local server.",
            400: "Check tool support and context size. Try /clear.",
        }.get(exc.code, "Check provider availability and model access.")
        error = Unavailable if exc.code in (408, 429, 500, 502, 503, 504) else RuntimeError
        raise error(f"Provider HTTP {exc.code}. {hint}") from None
    except (OSError, HTTPException) as exc:
        if isinstance(getattr(exc, "reason", exc), (TimeoutError, socket.timeout)):
            hint = (" Set COGBOT_LOCAL_TIMEOUT in seconds or use a smaller model."
                    if path == "/chat/completions" and base.startswith("http://127.0.0.1:") else "")
            raise ProviderTimeout(f"Provider timed out after {timeout}s without a response." + hint) from None
        raise Unavailable(f"Could not connect to {base}. Check the server and network.") from None
    except ValueError:
        raise RuntimeError("Invalid JSON response from provider.") from None


def model_ids(provider, port, keys):
    return [row["id"] for row in catalogue(provider, port, keys)]


def catalogue(provider, port, keys):
    base, key = route(provider, port, keys)
    claude = provider == "anthropic"
    result = exchange(base, key, "/v1/models?limit=100" if claude else "/models", claude=claude)
    items = result.get("data")
    if not isinstance(items, list):
        raise RuntimeError("No model list available. Enter a model ID manually.")
    rows = {}
    for item in items:
        if not isinstance(item, dict) or not valid_id(item.get("id")):
            continue
        name = item["id"]
        params = item.get("supported_parameters")
        caps = item.get("capabilities")
        tools = item.get("supports_tools")
        if isinstance(caps, dict):
            tools = caps.get("tools", tools)
        if isinstance(params, list):
            tools = "tools" in params
        context = item.get("context_length", item.get("max_input_tokens"))
        rows[name] = dict(id=name, tools=tools if type(tools) is bool else None,
                          context=context if type(context) is int and 0 < context <= 100000000 else None)
    return [rows[k] for k in sorted(rows)]


def inspect_model(provider, port, name, keys):
    if provider != "ollama":
        return next((r for r in catalogue(provider, port, keys) if r["id"] == name), None)
    base, key = route(provider, port, keys)
    result = exchange(base.removesuffix("/v1"), key, "/api/show", {"model": name})
    caps = result.get("capabilities")
    info = result.get("model_info")
    context = next((v for k, v in info.items() if k.endswith(".context_length")
                    and type(v) is int and v > 0), None) if isinstance(info, dict) else None
    return dict(id=name, tools="tools" in caps if isinstance(caps, list) else None, context=context)


def valid_id(value):
    return (isinstance(value, str) and 0 < len(value) <= 240 and value.isprintable()
            and value == value.strip() and not value.startswith(("sk-", "AIza", "ghp_", "github_pat_")))


def request(base, key, body, emit=None, meter=None):
    data = exchange(base, key, "/chat/completions", body, emit=emit, meter=meter)
    try:
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            raise OutputLimit("Model reached its output limit. Reduce the task or /clear.")
        if choice.get("finish_reason") == "content_filter":
            raise RuntimeError("Model stopped before finishing. Reduce the task or /clear.")
        return choice["message"]
    except (AttributeError, KeyError, IndexError, TypeError):
        raise RuntimeError("Malformed response. Choose a tool-capable chat model.") from None


def claude_step(base, key, model, system, messages, schemas, emit=None, meter=None):
    body = {"model": model, "max_tokens": 8192, "system": system, "messages": messages}
    if schemas:
        body["tools"] = [dict(name=s["name"], description=s["description"],
                              input_schema=s["parameters"]) for s in schemas]
    data = exchange(base, key, "/v1/messages", body, claude=True, emit=emit, meter=meter)
    blocks = data.get("content")
    if (data.get("stop_reason") in {"max_tokens", "refusal"} or not isinstance(blocks, list)
            or not all(isinstance(b, dict) for b in blocks)):
        raise RuntimeError("Incomplete Claude reply. Check model access or shorten the task.")
    text = "\n".join(b["text"] for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str))
    calls = [(b.get("name"), b.get("id"), b.get("input")) for b in blocks if b.get("type") == "tool_use"]
    return {"role": "assistant", "content": blocks}, text, calls


def probe(provider, port, model, keys, meter=None):
    """A minimal live inference, isolated from history and workspace tools."""
    base, key = route(provider, port, keys)
    messages = [{"role": "user", "content": "Reply with only OK."}]
    if provider == "anthropic":
        _, text, _ = claude_step(base, key, model, "Answer briefly.", messages, [], meter=meter)
    else:
        reply = request(base, key, {"model": model, "messages": messages}, meter=meter)
        text = reply.get("content") if isinstance(reply, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("No text returned. Check the selected model.")
