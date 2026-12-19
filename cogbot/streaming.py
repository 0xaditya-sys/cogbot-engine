"""Terminal streaming and bounded SSE assembly for the standalone runner."""
import json
from .workspace import safe_display


class Display:
    def __init__(self):
        self.parts = []

    def __call__(self, text, *args, **kwargs):
        if isinstance(text, str) and text:
            self.parts.append(text)
            print(safe_display(text), end="", flush=True)

    def finish(self, answer):
        shown = "".join(self.parts)
        if not shown:
            print(safe_display(answer))
        elif shown.rstrip().endswith(answer.rstrip()):
            print()
        elif answer.startswith(shown):
            print(safe_display(answer[len(shown):]))
        else:
            print("\n" + safe_display(answer))


def events(response):
    total = 0
    lines = []
    while True:
        raw = response.readline(1_000_001)
        total += len(raw)
        if len(raw) > 1_000_000 or total > 12_000_000:
            raise RuntimeError("Provider stream exceeded limits.")
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("data:"):
            lines.append(line[5:].lstrip(" "))
        if not line and lines:
            payload = "\n".join(lines)
            if payload == "[DONE]":
                return
            data = json.loads(payload)
            if not isinstance(data, dict) or data.get("error") or data.get("type") == "error":
                raise RuntimeError("Provider stream failed.")
            yield data
            lines = []
        if not raw:
            break


def assemble(response, emit, claude):
    parts, tools, blocks, inputs = [], {}, {}, {}
    usage = {}
    reason = None
    complete = False
    try:
        for event in events(response):
            if event.get("type") == "message_start":
                usage.update(event.get("message", {}).get("usage") or {})
            usage.update(event.get("usage") or {})
            if claude:
                kind = event.get("type")
                idx = event.get("index")
                if kind == "content_block_start":
                    block = blocks[idx] = event["content_block"]
                    if block["type"] == "text" and block.get("text"):
                        emit(block.get("text", ""))
                elif kind == "content_block_delta":
                    delta = event["delta"]
                    if delta["type"] == "text_delta":
                        blocks[idx]["text"] += delta["text"]
                        emit(delta["text"])
                    elif delta["type"] == "input_json_delta":
                        inputs.setdefault(idx, []).append(delta["partial_json"])
                    elif delta["type"] == "thinking_delta":
                        blocks[idx]["thinking"] += delta["thinking"]
                    elif delta["type"] == "signature_delta":
                        blocks[idx]["signature"] = delta["signature"]
                elif kind == "message_delta":
                    reason = event["delta"].get("stop_reason") or reason
                elif kind == "message_stop":
                    complete = True
                continue
            for choice in event.get("choices", []):
                if choice.get("index", 0) != 0:
                    continue
                reason = choice.get("finish_reason") or reason
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    parts.append(delta["content"])
                    emit(delta["content"])
                for call in delta.get("tool_calls") or []:
                    tool = tools.setdefault(call["index"], {"id": "", "type": "function",
                                                            "function": {"name": "", "arguments": ""}})
                    if call.get("id"):
                        tool["id"] = call["id"]
                    fn = call.get("function", {})
                    for field in ("name", "arguments"):
                        tool["function"][field] += fn.get(field) or ""
        if claude:
            if not complete or not reason:
                raise RuntimeError("Incomplete Claude stream.")
            for idx, chunks in inputs.items():
                blocks[idx]["input"] = json.loads("".join(chunks))
            return {"usage": usage, "stop_reason": reason, "content": [blocks[i] for i in sorted(blocks)]}
        if reason not in ("stop", "tool_calls"):
            raise RuntimeError("Incomplete provider stream. Retry or use --no-stream.")
        reply = {"role": "assistant", "content": "".join(parts) or None}
        if tools:
            reply["tool_calls"] = [tools[i] for i in sorted(tools)]
        return {"usage": usage, "choices": [{"message": reply, "finish_reason": reason}]}
    except (AttributeError, TypeError, KeyError, ValueError) as exc:
        raise RuntimeError("Invalid provider stream.") from exc
