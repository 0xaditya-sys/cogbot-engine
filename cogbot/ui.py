"""Cogbot terminal UI. Keep pipes, accessibility mode and small consoles linear."""
import os
import re
import shutil
import sys
import textwrap
import unicodedata

from . import __version__
from .workspace import safe_display

MINT, MUTED, BRIGHT, GOLD, RED = "38;5;79", "38;5;245", "1", "38;5;221", "38;5;210"
ESC = re.compile(r"\033\[[0-9;]*m")


def interactive():
    return (sys.stdin.isatty() and sys.stdout.isatty() and os.getenv("TERM") != "dumb"
            and not os.getenv("COGBOT_PLAIN"))


def color():
    return (interactive() and "NO_COLOR" not in os.environ and
            (os.name != "nt" or os.getenv("WT_SESSION") or os.getenv("TERM_PROGRAM")))


def paint(text, code):
    return f"\033[{code}m{text}\033[0m" if color() else text


def width():
    return min(108, max(16, shutil.get_terminal_size((84, 24)).columns - 2))


def size(text):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
               for c in ESC.sub("", text))


def fit(text, n):
    text = safe_display(str(text)).replace("\n", " ").replace("\t", " ")
    if n <= 0:
        return ""
    if size(text) <= n:
        return text
    out = ""
    for c in text:
        if size(out) + size(c) >= n:
            break
        out += c
    return out + "…"


def row(left, right, w):
    return left + " " * max(1, w - size(left) - size(right)) + right


def header(session, w):
    work, opts = session.work, session.opts
    model = f"{opts.provider} / {opts.model}" if opts.model else "/settings to choose a model"
    runner = getattr(work, "sandbox", "docker")
    info = f"{'full' if opts.runtime == 'hermes' else opts.runtime}  /  {opts.mode}  ·  {runner}"
    project = work.root.name
    branch = getattr(session, "branch", "")
    if branch:
        project += "  /  " + branch
    title = paint("Cogbot", "1;" + MINT)
    ver = paint("v" + __version__, MUTED)
    rule = paint("─" * w, MUTED)
    if w < 66:
        return [rule, row(title, ver, w) if w >= 25 else title,
                paint(fit(project, w), BRIGHT), fit(model, w),
                paint(fit(info, w), MUTED), rule]
    icon = ["   ▄  ▄   ", " ▟██████▙ ", " ██ ▀▀ ██ ", " ▀█▄▄▄▄█▀ "]
    left = [title + "  " + ver, paint(fit(project, w - 35), BRIGHT),
            fit(model, w - 35), paint(fit(info, w - 35), MUTED)]
    right = [paint("QUICK START", MUTED), "/plan    Explore code", "/fix     Repair tests", "/resume  Open a chat"]
    lines = [rule]
    for a, b, c in zip(icon, left, right):
        lines.append(row(paint(a, MINT) + "  " + b, c + " " * (21 - size(c)), w))
    lines.append(rule)
    return lines


def footer(session):
    work = session.work
    label = f"{session.opts.mode}  ·  {len(work.edits)} pending  ·  {session.opts.usage.compact()}"
    return fit(label, width())


def show_diff(work):
    if not work.edits:
        print("No pending changes.")
        return
    rich = interactive()
    if rich:
        print(paint(f"\n  REVIEW   {len(work.edits)} file(s)", "1;" + MINT))
    old = new = 0
    remaining = 0
    for raw in work.diff():
        line = safe_display(raw.removesuffix("\n").removesuffix("\r")).expandtabs(4)
        if not rich:
            print(line)
            continue
        match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))?", line)
        if match:
            old, removed, new, added = map(int, match.groups("1"))
            remaining = removed + added
            print(paint("  " + line, MUTED))
        elif not remaining and line.startswith(("--- ", "+++ ")):
            print(paint("  " + line, BRIGHT))
        elif line.startswith(("-", "+", " ")):
            sign = line[0]
            number = old if sign == "-" else new
            style = RED if sign == "-" else MINT if sign == "+" else "0"
            print(paint(f"{number:5}   ", MUTED) + paint(line, style))
            remaining -= 2 if sign == " " else 1
            old += sign != "+"
            new += sign != "-"
        else:
            print(paint("  " + line, MUTED))



def activity(name, detail=""):
    if interactive():
        label = name.removeprefix("cog_").replace("_", " ").capitalize()
        print(paint("  ◇ ", MINT) + paint(label, BRIGHT) + "  " + paint(fit(detail, width()-22), MUTED),
              file=sys.stderr, flush=True)
    else:
        print(safe_display(f"  · {name} {detail}"), file=sys.stderr)


def commands(help_text):
    for line in help_text.splitlines():
        match = re.match(r"^(/.*?) {2,}([^/ ].*)$", line.strip())
        if match:
            yield match.groups()


def help_panel(text):
    if not interactive():
        print(text)
        return
    sections = {"/settings": "MODEL", "/plan": "WORKSPACE", "/sessions": "HISTORY",
                "/fix": "EXECUTION", "/git": "VERSION CONTROL", "/lsp": "TOOLS"}
    for labels, desc in commands(text):
        title = sections.get(labels.split()[0])
        if title:
            print(paint("\n  " + title, "1;" + MINT))
        if width() < 55:
            print(paint("  " + labels, BRIGHT))
            print(paint(textwrap.fill(desc, width(), initial_indent="    ", subsequent_indent="    "), MUTED))
        else:
            wrapped = textwrap.wrap(desc, width() - 30)
            print(paint("  " + labels.ljust(28), BRIGHT) + paint(wrapped[0], MUTED))
            for line in wrapped[1:]:
                print(" " * 30 + paint(line, MUTED))
    print(paint("\n  Ctrl+C cancels a turn. Use /key for hidden key entry.", MUTED))


class Composer:
    def __init__(self, session, help_text):
        self.session = session
        self.editor = None
        if not interactive() or "NO_COLOR" in os.environ:
            return
        try:
            from prompt_toolkit import PromptSession
            from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
            from prompt_toolkit.completion import Completer, Completion
            from prompt_toolkit.key_binding import KeyBindings
            from prompt_toolkit.styles import Style
        except ImportError:
            return
        entries = {name: desc for labels, desc in commands(help_text)
                   for name in re.findall(r"/[\w-]+", labels)}

        class Commands(Completer):
            def get_completions(self, document, complete_event):
                word = document.text_before_cursor
                if word.startswith("/") and " " not in word:
                    for name, desc in sorted(entries.items()):
                        if word[1:].lower() in name[1:]:
                            yield Completion(name, start_position=-len(word), display_meta=desc)

        bindings = KeyBindings()

        @bindings.add("escape", "enter")
        def newline(event):
            event.current_buffer.insert_text("\n")

        @bindings.add("c-g")
        def mode(event):
            modes = ["code", "plan", "review"]
            opts = session.opts
            opts.mode = modes[(modes.index(opts.mode) + 1) % 3]
            event.app.invalidate()

        style = Style.from_dict({
            "prompt": "bold #58d6b3", "bottom-toolbar": "noreverse #91ada7 bg:default",
            "completion-menu.completion": "bg:#182428 #d4e2df",
            "completion-menu.completion.current": "bg:#67d9b8 #10241f bold",
            "completion-menu.meta.completion": "bg:#182428 #9bafaa",
            "completion-menu.meta.completion.current": "bg:#29433f #e3fff5",
            "auto-suggestion": "#728681"})
        self.editor = PromptSession(completer=Commands(), complete_while_typing=True, reserve_space_for_menu=6,
                                    key_bindings=bindings, auto_suggest=AutoSuggestFromHistory(), style=style,
                                    bottom_toolbar=lambda: footer(session), enable_history_search=False)

    def read(self):
        if not interactive():
            return input(f"\n{self.session.opts.mode} > ")
        print(paint("\n" + "─" * width(), MUTED))
        if self.editor:
            return self.editor.prompt(lambda: [("class:prompt", f"  {self.session.opts.mode}  ❯ ")])
        print(footer(self.session))
        return input("  ❯ ")
