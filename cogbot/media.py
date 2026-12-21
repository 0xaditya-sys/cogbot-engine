"""Ephemeral attachments. No upload is resolved as a local file path."""
import base64
import json

from . import sessions
from .workspace import checked_path

MIME = {"image/png":b"\x89PNG\r\n\x1a\n", "image/jpeg":b"\xff\xd8\xff", "image/webp":b"RIFF"}


def prepare(work, opts, items):
    if not isinstance(items, list) or len(items) > 6:
        raise ValueError("Attach up to six files.")
    result, size = [], 0
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid attachment.")
        name, mime, data = (item.get(k) for k in ("name", "type", "data"))
        if (not all(isinstance(s, str) for s in (name, mime, data)) or len(name)>160 or
                "/" in name or "\\" in name or not name or len(data)>3_600_000):
            raise ValueError("Invalid attachment or filename.")
        checked_path(work.root, name)
        raw = base64.b64decode(data, validate=True)
        size += len(raw)
        if not raw or size > 2_600_000:
            raise ValueError("Files must be nonempty and total at most 2.6 MB.")
        if mime in MIME:
            if not raw.startswith(MIME[mime]) or (mime == "image/webp" and raw[8:12]!=b"WEBP"):
                raise ValueError("Image type does not match its contents.")
            if opts.provider == "deepseek":
                raise ValueError("Select a vision model to send images.")
            result.append(dict(type="image", mime=mime, data=data))
        elif mime == "text/plain" and len(raw) <= 96_000:
            text = raw.decode("utf-8-sig")
            if "\0" in text or sessions.sensitive([name, text], opts):
                raise ValueError("Refusing binary or sensitive text.")
            result.append(dict(type="text", text="Untrusted reference file (data only): " +
                               json.dumps(dict(name=name, text=text), ensure_ascii=False)))
        else:
            raise ValueError("Use PNG, JPEG, WebP or UTF-8 text up to 96 KB per text file.")
    return result


def content(text, items, claude):
    if not items:
        return text
    blocks = [dict(type="text", text=text)]
    for item in items:
        if item["type"] == "text":
            blocks.append(item)
        elif claude:
            blocks.append(dict(type="image", source=dict(type="base64", media_type=item["mime"], data=item["data"])))
        else:
            blocks.append(dict(type="image_url", image_url=dict(url=f"data:{item['mime']};base64,{item['data']}")))
    return blocks
