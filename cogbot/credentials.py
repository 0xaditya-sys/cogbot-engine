"""Session credentials and Windows generic credentials. Never write a key into preferences."""
import ctypes
from ctypes import wintypes as win
import getpass
import os
import sys
import warnings


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", win.DWORD), ("Type", win.DWORD), ("TargetName", win.LPWSTR),
        ("Comment", win.LPWSTR), ("LastWritten", win.FILETIME),
        ("CredentialBlobSize", win.DWORD), ("CredentialBlob", ctypes.c_void_p),
        ("Persist", win.DWORD), ("AttributeCount", win.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", win.LPWSTR), ("UserName", win.LPWSTR),
    ]


def _vault(provider, action, value=None):
    if sys.platform != "win32":
        raise RuntimeError("Windows Credential Manager is unavailable on this platform.")
    target = "Cogbot/api/" + provider
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    ptr = ctypes.POINTER(Credential)
    api.CredReadW.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD, ctypes.POINTER(ptr)]
    api.CredWriteW.argtypes = [ptr, win.DWORD]
    api.CredDeleteW.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD]
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    generic, local_machine, not_found = 1, 2, 1168
    if action == "read":
        cred = ptr()
        if api.CredReadW(target, generic, 0, ctypes.byref(cred)):
            try:
                return ctypes.string_at(cred.contents.CredentialBlob,
                                        cred.contents.CredentialBlobSize).decode("utf-8")
            finally:
                api.CredFree(cred)
    elif action == "save":
        data = value.encode("utf-8")
        buf = ctypes.create_string_buffer(data)
        cred = Credential(Type=generic, TargetName=target, UserName=provider,
                          CredentialBlobSize=len(data), Persist=local_machine,
                          CredentialBlob=ctypes.cast(buf, ctypes.c_void_p))
        if api.CredWriteW(ctypes.byref(cred), 0):
            return
    elif action == "delete":
        if api.CredDeleteW(target, generic, 0):
            return
    else:
        raise ValueError("Unsupported credential action.")
    code = ctypes.get_last_error()
    if code == not_found and action != "save":
        return None
    raise RuntimeError(f"Credential Manager error {code}. Use a session key or environment variable.")


def hidden_key(provider):
    if not sys.stdin.isatty():
        raise ValueError("Key entry requires an interactive terminal.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass(f"{provider} API key (hidden, Enter cancels) > ").strip()
        except getpass.GetPassWarning:
            raise ValueError("No hidden input available. Use a terminal.") from None
    if key and (not key.isascii() or not key.isprintable() or " " in key or len(key) > 2500):
        raise ValueError("Expected a single API key without whitespace.")
    return key


class Keys:
    def __init__(self):
        self.session = {}

    def get(self, provider, env):
        if not env:
            return "local-only", "local"
        if provider in self.session:
            return self.session[provider], "session"
        if os.environ.get(env, "").strip():
            return os.environ[env].strip(), "environment"
        if sys.platform == "win32":
            saved = _vault(provider, "read")
            if saved:
                return saved, "Windows vault"
        return None, "no key"

    def set(self, provider, value, save=False):
        if save:
            _vault(provider, "save", value)
        self.session[provider] = value

    def forget(self, provider):
        self.session.pop(provider, None)
        if sys.platform == "win32":
            _vault(provider, "delete")
