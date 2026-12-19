"""Per-launch token and USD accounting without assumptions about provider pricing."""
from collections import defaultdict
import json
import math
import threading


def number(x):
    return x if type(x) in (float, int) and math.isfinite(x) and x >= 0 else 0


def estimate(value):
    return max(1, len(json.dumps(value, ensure_ascii=False, default=str).encode()) // 4)


class Usage:
    def __init__(self, opts):
        self.opts = opts
        self.rates = {}
        self.rows = defaultdict(lambda: [0, 0, 0, 0.0, 0, 0])
        self.lock = threading.Lock()
        self.current = self.limit = 0
        self.approx = False
        self.last = None

    def model(self):
        return self.opts.provider, self.opts.model

    def configure(self, arg):
        if not self.opts.model:
            raise ValueError("Select a model first.")
        if arg == "clear":
            self.rates.pop(self.model(), None)
            return "Rate override cleared."
        try:
            a, b = map(float, arg.split())
            if not all(0 <= v <= 1e6 for v in (a, b)):
                raise ValueError
        except ValueError:
            raise ValueError("Use /rates INPUT OUTPUT in USD per million tokens.") from None
        self.rates[self.model()] = (a, b)
        return f"Future estimates for {self.opts.model} use ${a:g} in / ${b:g} out per million."

    def record(self, inp, out, cost=None, calls=1, approx=False, context=0, limit=0, child=False):
        key = self.model()
        with self.lock:
            row = self.rows[key]
            calls = max(1, int(number(calls)))
            row[0] += calls
            row[1] += int(inp)
            row[2] += int(out)
            row[5] += int(approx)
            if key in self.rates:
                a, b = self.rates[key]
                cost = (a * inp + b * out) / 1e6
            if type(cost) in (int, float) and math.isfinite(cost) and cost >= 0:
                row[3] += cost
            else:
                row[4] += calls
            if not child:
                self.last = key
                self.current = int(context or inp + out)
                self.limit = int(number(limit))
                self.approx = approx

    def portable(self, body, data):
        stats = data.get("usage") or {}
        if not isinstance(stats, dict):
            stats = {}
        inp = number(stats.get("input_tokens", stats.get("prompt_tokens")))
        inp += number(stats.get("cache_read_input_tokens")) + number(stats.get("cache_creation_input_tokens"))
        out = number(stats.get("output_tokens", stats.get("completion_tokens")))
        self.record(inp or estimate(body), out or estimate(data), stats.get("cost"), approx=not (inp and out))

    def hermes(self, agent, result, child):
        inp = number(agent.session_input_tokens) or number(agent.session_prompt_tokens)
        out = number(agent.session_output_tokens) or number(agent.session_completion_tokens)
        engine = getattr(agent, "context_compressor", None)
        actual = number(getattr(engine, "last_prompt_tokens", None))
        history = result.get("messages") or []
        cost = agent.session_estimated_cost_usd if agent.session_cost_status in ("estimated", "known", "exact", "reported") else None
        self.record(inp or estimate(history[:-1]), out or estimate(result.get("final_response")),
                    cost, agent.session_api_calls, approx=not (inp and out),
                    context=actual or estimate(history), limit=getattr(engine, "context_length", None), child=child)
        if not child and not actual:
            self.approx = True

    def compact(self):
        context = "—"
        if self.last == self.model() and self.current:
            context = ("~" if self.approx else "") + f"{self.current:,}"
            if self.limit:
                context += f"/{self.limit:,}"
        spent = sum(row[3] for row in self.rows.values())
        unknown = sum(row[4] for row in self.rows.values())
        known = sum(row[0] for row in self.rows.values()) - unknown
        cost = (f"${spent:.5f}" + (" + ?" if unknown else "")) if known else "—"
        return f"ctx {context}  ·  est {cost}"

    def report(self):
        lines = ["Usage this launch   ·   " + self.compact()]
        for key, (calls, inp, out, cost, unknown, estimated) in self.rows.items():
            prefix = "~" if estimated else ""
            amount = f"${cost:.6f}" if unknown < calls else "unpriced"
            if unknown and unknown < calls:
                amount += f" + {unknown} unpriced calls"
            lines.append(f"  {' / '.join(key)}   {calls} calls   {prefix}{inp:,} in   {prefix}{out:,} out   {amount}")
        return "\n".join(lines + ["~ approximate tokens   ·   /rates INPUT OUTPUT sets USD per million for future calls"])
