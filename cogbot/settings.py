"""Only an endpoint selection and model identifier are persisted here."""
import json
import os
from pathlib import Path
import sys
import tempfile

from .credentials import hidden_key
from .providers import PROVIDERS, model_ids, valid_id
from .workspace import safe_display


def preferences():
    return Path.home() / ".cogbot" / "settings.json"


def load():
    try:
        data = json.loads(preferences().read_text(encoding="utf-8"))
        provider = data["provider"]
        model = data["model"]
        port = data.get("port")
        if provider in PROVIDERS and valid_id(model) and (port is None or (
                type(port) is int and 0 < port <= 65535 and not PROVIDERS[provider][1])):
            return provider, model, port
    except (ValueError, OSError, KeyError, TypeError):
        pass
    return "ollama", None, None


def save(provider, model, port):
    path = preferences()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as file:
        json.dump({"provider": provider, "model": model, "port": port}, file)
    try:
        os.replace(file.name, path)
    finally:
        Path(file.name).unlink(missing_ok=True)


def show_providers(keys):
    for i, (provider, (url, env)) in enumerate(PROVIDERS.items(), 1):
        try:
            _, status = keys.get(provider, env)
        except RuntimeError:
            status = "vault unavailable"
        print(f"  {i}  {provider:<12} {status:<18} {url}")


def key_prompt(keys, provider):
    if provider not in PROVIDERS or not PROVIDERS[provider][1]:
        raise ValueError("Use /key followed by a hosted provider name only.")
    value = hidden_key(provider)
    if not value:
        return
    persist = sys.platform == "win32" and input(
        "Save in Windows Credential Manager for future sessions? [y/N] ").strip().lower() in ("y", "yes")
    try:
        keys.set(provider, value, save=persist)
    except RuntimeError:
        keys.set(provider, value)
        print("Vault unavailable. Using this key for this session only.")
        return
    print("Saved in Windows Credential Manager." if persist else "Key active for this session only.")
    if os.environ.get(PROVIDERS[provider][1]):
        print("An environment key will take priority over the vault at the next launch.")


def choose_model(provider, port, keys, query=""):
    ids = [m for m in model_ids(provider, port, keys) if query.casefold() in m.casefold()]
    if not ids:
        raise ValueError("No matching models. Enter a model ID with /model PROVIDER ID.")
    for i, mid in enumerate(ids[:40], 1):
        print(f"  {i:>2}  {safe_display(mid)}")
    if len(ids) > 40:
        print(f"Showing 40 of {len(ids)}. Narrow with /models SEARCH.")
    choice = input("Choose number, type an ID, or Enter to cancel > ").strip()
    if choice.isdecimal():
        if not 1 <= int(choice) <= min(40, len(ids)):
            raise ValueError("Choose a listed model number.")
        return ids[int(choice) - 1]
    return choice


def configure(opts):
    show_providers(opts.keys)
    provider = input(f"Provider name or number [{opts.provider}] > ").strip().lower() or opts.provider
    if provider.isdecimal() and 1 <= int(provider) <= len(PROVIDERS):
        provider = list(PROVIDERS)[int(provider)-1]
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider. Run /providers for choices.")
    port = opts.port if opts.provider == provider else None
    env = PROVIDERS[provider][1]
    if env:
        try:
            existing, source = opts.keys.get(provider, env)
        except RuntimeError:
            existing, source = None, None
        if not existing or input(f"Using {source} key. Replace? [y/N] ").strip().lower() in ("y", "yes"):
            key_prompt(opts.keys, provider)
    else:
        default = port or (11434 if provider == "ollama" else 1234)
        value = input(f"Local server port [{default}] > ").strip()
        if value:
            port = int(value)
            if not 1 <= port <= 65535:
                raise ValueError("Invalid port.")
    model = input("Model ID, ? to fetch available models, or Enter to cancel > ").strip()
    if model == "?":
        model = choose_model(provider, port, opts.keys)
    return provider, model, port
