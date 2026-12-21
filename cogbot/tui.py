"""Full-screen client over the same session, tools and approvals as the line CLI."""
import builtins
import contextlib
import getpass
import io
import os
import threading

from . import runner
from .shell import HELP, Session
from .workspace import safe_display


def run(opts):
    try:
        from prompt_toolkit.application import Application
        from prompt_toolkit.filters import Condition
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.layout import Layout, HSplit, Window
        from prompt_toolkit.layout.controls import FormattedTextControl
        from prompt_toolkit.layout.processors import ConditionalProcessor, PasswordProcessor
        from prompt_toolkit.lexers import PygmentsLexer
        from prompt_toolkit.styles import Style
        from prompt_toolkit.widgets import TextArea
        from pygments.lexers import DiffLexer
    except ImportError:
        raise ValueError("Install prompt-toolkit and pygments, or use the managed Cogbot CLI.") from None
    os.environ["COGBOT_PLAIN"] = "1"
    s = Session(opts)
    if opts.resume:
        s.resume(opts.resume)
    else:
        s.refresh()
    kb = KeyBindings()
    wake = threading.Event()
    lock = threading.RLock()
    log = ["Ready. Ask for changes or type /help.\n"]
    commands = []
    prompt = dict(message="", secret=False, response=None)
    view = dict(page="chat", busy=False, index=0, offset=0, expanded=False, dirty=True)
    screen = TextArea(read_only=True, scrollbar=True, wrap_lines=True, focusable=True)
    hidden = Condition(lambda: prompt["secret"])
    entry = TextArea(height=1, multiline=False, prompt=" ❯ ", input_processors=[
        ConditionalProcessor(PasswordProcessor(), filter=hidden)])
    diff, plain = PygmentsLexer(DiffLexer), screen.control.lexer

    def banner():
        return f"  Cogbot   {s.work.root.name}    {opts.mode} / {opts.model or 'choose a model'}    {len(s.work.edits)} files    {view['page'].upper()}"
    def line(fn, style):
        return Window(FormattedTextControl(fn), height=1, style=style)
    def status():
        if prompt["message"]:
            return "  "+prompt["message"]+"    Esc to decline"
        rows = s.timeline.snapshot()
        active = rows[-1]["name"] if rows and rows[-1]["status"]=="running" else ""
        return "  "+("Working  "+active if view["busy"] else "Ready")+"   "+opts.usage.compact()

    def refresh():
        with lock:
            if not view["dirty"]:
                return
            view["dirty"] = False
            page = view["page"]
            if page == "tools":
                rows = s.timeline.snapshot()
                index = len(rows)-1-min(view["offset"], max(0,len(rows)-1))
                parts = []
                for n, row in enumerate(rows):
                    parts.append(("▶ " if n==index else "  ") + row["name"] + "   " + row["status"] +
                                 (f"  {row['elapsed']}s" if "elapsed" in row else ""))
                    if n==index and view["expanded"]:
                        parts.extend([row["args"], row["detail"]])
                body = "\n".join(parts) or "No calls yet. Use ↑ ↓ and Enter to inspect a call."
                pos = body.find("▶ ")
            elif page == "diff":
                body = "".join(s.work.diff()) if not view["busy"] else "Waiting for the current turn…"
                body = body or "No pending edits."
                pos = 0
            elif page == "help":
                body, pos = HELP, 0
            else:
                body = "".join(log)
                pos = len(body)
            screen.control.lexer = diff if page=="diff" else plain
            screen.text = safe_display(body)
            screen.buffer.cursor_position = max(0,min(pos,len(screen.text)))

    def repaint():
        view["dirty"]=True
        app.invalidate()

    class Output(io.TextIOBase):
        def write(self, text):
            if text:
                with lock:
                    log.append(text)
                    if len(log)>600 or len(text)>100000:
                        log[:]=["".join(log)[-120000:]]
                repaint()
            return len(text)

    output = Output()
    def ask(message="", *args, secret=False, **kwargs):
        wake.clear()
        prompt.update(message=safe_display(message), secret=secret, response=None)
        view["page"]="chat"
        def reset():
            entry.text=""
            app.layout.focus(entry)
            repaint()
        app.loop.call_soon_threadsafe(reset)
        wake.wait()
        reply = prompt["response"]
        prompt.update(message="", secret=False)
        if reply is None:
            raise KeyboardInterrupt
        return reply

    def approve(details, word):
        output.write("\n"+details+"\n")
        return ask("Type "+word+" to allow") == word

    def execute(command):
        token = runner.APPROVER.set(approve)
        previous, password = builtins.input, getpass.getpass
        try:
            builtins.input = ask
            getpass.getpass = lambda *a, **kw: ask(*a, secret=True, **kw)
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                if s.handle(command):
                    app.loop.call_soon_threadsafe(app.exit)
        except (KeyboardInterrupt, EOFError):
            output.write("\nCancelled.\n")
        except Exception as exc:
            output.write("\n"+str(exc)+"\n")
        finally:
            builtins.input, getpass.getpass = previous, password
            runner.APPROVER.reset(token)
            view["busy"]=False
            repaint()

    def submit(command):
        if view["busy"] or not command.strip():
            return
        view.update(page="chat",busy=True,index=0)
        if not command.startswith("/key "):
            commands.append(command)
            del commands[:-100]
            output.write("\n❯ "+command+"\n")
        threading.Thread(target=execute,args=(command,),daemon=True).start()
        repaint()

    @kb.add("enter",eager=True)
    def send(event):
        if prompt["message"]:
            prompt["response"]=entry.text
            entry.text=""
            wake.set()
        elif view["page"]=="tools" and not entry.text:
            view["expanded"]=not view["expanded"]
            repaint()
        elif not view["busy"]:
            command=entry.text
            entry.text=""
            submit(command)

    @kb.add("up",eager=True)
    @kb.add("down",eager=True)
    def move(event):
        delta=1 if event.key_sequence[-1].key.value=="up" else -1
        if prompt["message"]:
            return
        if view["page"]=="tools":
            view["offset"]=min(max(0,len(s.timeline.snapshot())-1), max(0,view["offset"]+delta))
            repaint()
        elif commands:
            view["index"]=min(len(commands), max(0,view["index"]+delta))
            entry.text=commands[-view["index"]] if view["index"] else ""
            entry.buffer.cursor_position=len(entry.text)

    @kb.add("pageup", eager=True)
    @kb.add("pagedown", eager=True)
    def scroll(event):
        amount=max(1,app.output.get_size().rows-8)
        if event.key_sequence[-1].key.value=="pageup":
            screen.buffer.cursor_up(amount)
        else:
            screen.buffer.cursor_down(amount)

    @kb.add("escape",eager=True)
    @kb.add("c-c",eager=True)
    def cancel(event):
        entry.text=""
        if prompt["message"]:
            prompt["response"]=None
            wake.set()
        else:
            view["page"]="chat"
            repaint()

    @kb.add("c-q",eager=True)
    def quit_app(event):
        submit("/exit")

    @kb.add("c-g",eager=True)
    def mode(event):
        if not view["busy"]:
            opts.mode={"code":"plan","plan":"review","review":"code"}[opts.mode]
            repaint()

    def switch(page):
        def handler(event):
            if not prompt["message"]:
                view["page"]=page
                repaint()
        return handler

    for key,page in (("f1","help"),("f2","chat"),("f3","tools"),("f4","diff")):
        kb.add(key,eager=True)(switch(page))
    layout=HSplit([line(banner,"class:title"),screen,line(status,"class:status"),entry,
                   line(lambda:"  F1 Help  F2 Chat  F3 Tools  F4 Diff  ↑↓ Select  Enter Expand  Ctrl+G Mode  Ctrl+Q Exit","class:hint")])
    app=Application(layout=Layout(layout,focused_element=entry),full_screen=True,key_bindings=kb,
                    style=Style.from_dict({"title":"bg:#25343a #b2f5dd bold","status":"#b9dcff bg:#222730",
                                           "hint":"#a6aeb8","pygments.generic.inserted":"#88e3ab",
                                           "pygments.generic.deleted":"#ff9999"}),
                    before_render=lambda _: refresh(),min_redraw_interval=0.04)
    s.timeline.notify=lambda row: repaint()
    try:
        app.run()
    finally:
        wake.set()
    return 0
