"""Regression tests for recovery, concurrent workers and review-time correctness."""
import concurrent.futures
import contextlib
import io
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cogbot import autonomy, contracts, engine, forge, jobs, lsp, native, project, providers, remote, runner, sessions
from cogbot.changes import Changes
from cogbot.credentials import Keys
from cogbot.service import Service
from cogbot.sdk import Cogbot, CogbotError
from cogbot.workspace import Workspace


class Autonomy(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.root = self.home / "app"
        self.root.mkdir()
        self.put("lib.py", "def old(): return 1\n")
        self.put("app.py", "from lib import old\nprint(old())\n")
        self.opts = SimpleNamespace(repo=self.root, runtime="portable", keys=Keys(), mode="code",
            port=1234, provider="local", model="fixture", access="files", no_save=False,
            include_untracked=False, no_stream=True, steps=5, test=["python","-m","unittest"],
            listen_port=0, allow_apply=True, image="python:3.12-slim", sandbox="docker", rounds=1,
            persist_sessions=True, concurrent=2, check=["pyright lib.pyi", "ruff check src"])
        self.commands = []
        self.exit = 0

    def put(self, name, content):
        target = self.root/name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(content.encode())

    def verify(self, work, command, **kwargs):
        self.commands.append(command)
        return (self.exit, "type diagnostic") if command[0] == "pyright" else (0, "OK")

    def infer(self, tools, opts, prompt):
        if prompt.startswith(autonomy.PLAN):
            return json.dumps([dict(ids=[1], action="rename API", files=["app.py","lib.py"], check="call")])
        if opts.mode == "plan":
            return json.dumps([dict(id=1, met=True, path="lib.py", evidence="L1", reason="API renamed")])
        for path, text in tools.work.base.items():
            if "old" in text:
                tools.work.edit(path, text, text.replace("old", "new"), whole=True)
        return "done"

    @contextlib.contextmanager
    def api(self):
        with Service(self.opts) as server, patch.object(engine, "portable", self.infer), \
                patch.object(runner, "verify", self.verify):
            thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()
            try:
                yield Cogbot("http://"+server.host, server.token, timeout=6)
            finally:
                server.shutdown()
                thread.join(5)

    def test_repair_restart_select_revalidate(self):
        self.exit = 1
        with self.api() as client:
            s = client.prompt(client.create(), "Rename old to new", "auto")
            self.assertEqual(s["proposal"]["status"], "needs-review")
            self.assertIn("command 1", str(s["proposal"]["blockers"]))
            with self.assertRaises(CogbotError):
                client.apply(s, confirm=True)
            self.assertIn("old", (self.root/"lib.py").read_text())
            self.assertEqual(self.commands[-1], ["ruff", "check", "src"])
            copy = client.fork(s)
            self.assertIsNone(copy["proposal"])
            client.close(copy)
        self.exit = 0
        with self.api() as client:
            self.assertEqual(len(client.sessions()), 1)
            self.assertEqual(client.get(s)["proposal"]["status"], "needs-review")
            events = []
            retry = client.retry(s, on_event=lambda kind, data: events.append(kind))
            self.assertIn("phase", events)
            self.assertEqual(retry["proposal"]["status"], "verified")
            selected = client.select(retry, ["lib.py"])
            self.assertTrue(selected["proposal"]["findings"])
            self.assertEqual(selected["proposal"]["status"], "needs-review")
            with self.assertRaises(CogbotError):
                client.apply(selected, confirm=True)
            with self.assertRaises(CogbotError):
                client.apply(retry, confirm=True)
            self.assertEqual(client.retry(selected)["proposal"]["status"], "needs-review")

    def test_restart_invalidates_old_verification(self):
        with self.api() as client:
            s = client.prompt(client.create(), "Rename old to new", "auto")
            self.assertEqual(s["proposal"]["status"], "verified")
        with self.api() as client:
            with self.assertRaises(CogbotError):
                client.apply(s, confirm=True)
            client.apply(client.retry(s), confirm=True)
            self.assertIn("new", (self.root/"lib.py").read_text())
        with self.api() as client:
            self.assertIsNone(client.get(s)["proposal"])

    def test_workspace_drift_blocks_recovery(self):
        with self.api() as client:
            s = client.prompt(client.create(), "Rename old to new", "auto")
        self.put("app.py", "# external edit")
        with self.api() as client:
            self.assertEqual(client.get(s)["proposal"]["status"], "stale")
            with self.assertRaises(CogbotError):
                client.retry(s)
            with self.assertRaises(CogbotError):
                client.apply(s, confirm=True)
            client.close(s)

    def test_simultaneous_sessions_exclusive_apply(self):
        barrier = threading.Barrier(3)
        release = threading.Event()

        def turn(*args):
            barrier.wait(timeout=5)
            release.wait(5)
            return "ok"

        with self.api() as c, concurrent.futures.ThreadPoolExecutor(2) as workers:
            pending = c.prompt(c.create(), "Rename old", "code")
            first, second = c.create(), c.create()
            with patch.object(engine, "portable", turn):
                a = workers.submit(c.prompt, first, "one")
                b = workers.submit(c.prompt, second, "two")
                try:
                    barrier.wait(timeout=5)
                    self.assertCountEqual(c.status()["activeSessions"], [first["id"],second["id"]])
                    with self.assertRaises(CogbotError):
                        c.apply(pending, confirm=True)
                    c.cancel(first)
                finally:
                    release.set()
                with self.assertRaises(CogbotError):
                    a.result()
                self.assertEqual(b.result()["answer"], "ok")
            c.apply(pending, confirm=True)

    def test_final_check_binds_exact_patch(self):
        work = Workspace(self.root)
        work.edit("lib.py", "return 1", "return 2")
        work.verification = dict(snapshot=jobs.snapshot(work), settings=jobs.settings(work, self.opts),
                                 options=project.options(self.opts), goal="Increase return value", accepted="earlier")
        key = sessions.save(work, self.opts, None, [{"role":"user","content":"go"},{"role":"assistant","content":"ok"}])
        other = Workspace(self.root)
        sessions.restore(other, self.opts, key)
        with patch.object(runner, "authorize"), patch.object(runner, "verify", self.verify):
            self.exit = 1
            with self.assertRaisesRegex(ValueError, "failed verification"):
                Changes(self.opts).apply(other)
            self.assertIn("return 1", (self.root/"lib.py").read_text())
            self.exit = 0
            Changes(self.opts).apply(other)
            self.assertIn("return 2", (self.root/"lib.py").read_text())

    def test_fifteen_files_and_external_edit(self):
        for i in range(13):
            self.put(f"pkg/worker{i}.py", "from lib import old\nvalue = old()\n")
        work = Workspace(self.root)
        for path, text in work.base.items():
            work.edit(path, text, text.replace("old", "new"), whole=True)
        self.assertEqual(len(work.edits), 15)
        self.assertFalse(contracts.findings(work))
        last = work.edits.pop("pkg/worker0.py")
        self.assertTrue(contracts.findings(work))
        work.edits["pkg/worker0.py"] = last
        self.put("pkg/worker12.py", "external = True\n")
        with self.assertRaises(ValueError):
            Changes(self.opts).apply(work)
        self.assertIn("old", (self.root/"lib.py").read_text())
        self.assertIn("external", (self.root/"pkg/worker12.py").read_text())

    def test_sql_schema_package(self):
        self.put("schema.json", '{"required":["name"]}')
        self.put("data/example.json", '{"$schema":"../schema.json","name":"OK"}')
        self.put("package.json", '{"dependencies":{"foo":"1"}}')
        self.put("package-lock.json", '{"packages":{"":{"dependencies":{"foo":"1"}}}}')
        self.put("query.ts", "db.query('SELECT total, name FROM bills')")
        work = Workspace(self.root)
        work.edit("schema.json", "name", "title")
        work.edit("package.json", "1", "2")
        work.edit("migrations/001.sql", "", "ALTER TABLE bills RENAME COLUMN total TO amount;")
        self.assertEqual(len(contracts.findings(work)), 3)
        work.edit("query.ts", "total", "amount")
        work.edit("data/example.json", "name", "title")
        work.edit("package-lock.json", "1", "2")
        self.assertFalse(contracts.findings(work))
        self.assertIn("schema.json", work.index().dependencies().forward["data/example.json"])

    def test_semantic_warm_start_and_lsp(self):
        for i in range(2):
            w = Workspace(self.root)
            w._index.catalog.folder = self.home / "index"
            self.assertTrue(w.index().semantic.rank("old"))
            self.assertEqual(w.index().catalog.vector_hits, 2*i)
        with patch("shutil.which", return_value=str(self.root/"pyright")):
            self.assertFalse(lsp.discover(w))
        with patch("shutil.which", return_value=str(self.home/"hostpyright")):
            self.assertIn(".py", lsp.discover(w))

    def test_provider_capabilities(self):
        with patch.object(providers,"exchange",return_value={"capabilities":["completion"],"model_info":{"foo.context_length":8192}}):
            result = providers.inspect_model("ollama",None,"local",self.opts.keys)
            self.assertEqual(result, dict(id="local", tools=False, context=8192))

    def test_token_rotation_and_issuer_boundaries(self):
        client = remote.Client.__new__(remote.Client)
        client.config = dict(token_url="https://id.example/token", client_id="demo")
        client.url, client.refresh = "https://mcp.example/", None
        client.credentials(dict(token_type="bearer",access_token="access",refresh_token="first",expires_in=0))
        with patch.object(remote, "exchange",return_value=io.BytesIO(
                b'{"token_type":"Bearer","access_token":"renewed","refresh_token":"next"}')):
            client.renew()
        self.assertEqual((client.token, client.refresh), ("renewed","next"))
        with patch.object(remote,"exchange",return_value=io.BytesIO(
                b'{"issuer":"https://id.example","authorization_endpoint":"https://other.example/auth"}')):
            with self.assertRaises(ValueError):
                remote.discover({"issuer":"https://id.example"})

    def test_draft_new_tests_only(self):
        w = Workspace(self.root)
        w.edit("tests/test_price.py","","def test_price(): assert 1\n")
        with patch("cogbot.changes.git", return_value=""):
            self.assertEqual(forge.tree_entries(w,self.opts)[0]["mode"], "100644")
            w.edit("conftest.py", "", "raise RuntimeError()")
            with self.assertRaises(ValueError):
                forge.tree_entries(w,self.opts)

    def test_provider_failure_preserves_checked_overlay(self):
        def interrupted(tools, opts, prompt):
            if prompt.startswith(autonomy.REVIEW):
                raise providers.Unavailable("transient provider outage")
            return self.infer(tools, opts, prompt)
        with self.api() as c, patch.object(engine,"portable", interrupted):
            s = c.prompt(c.create(), "Rename old to new", "auto")
            self.assertEqual(s["proposal"]["status"], "needs-review")
            self.assertIn("Provider unavailable", str(s["proposal"]["blockers"]))
            with self.assertRaises(CogbotError):
                c.apply(s, confirm=True)
        with self.api() as c:
            self.assertEqual(c.retry(s)["proposal"]["status"],"verified")

    def test_parallel_new_dependency_rolls_back(self):
        from cogbot import parallel
        self.put("a.py", "A = 1\n")
        self.put("b.py", "B = 2\n")
        w = Workspace(self.root)
        steps = [dict(ids=[1], files=["a.py"]),dict(ids=[2], files=["b.py"])]
        def edit(work, opts, step, context):
            path = step["files"][0]
            return {path:"from b import B\nA = B\n" if path=="a.py" else "B = 3\n"}
        with patch.object(parallel, "editor", edit), self.assertRaisesRegex(parallel.MergeRejected,"New dependency"):
            parallel.implement(w,self.opts,steps,"task",lambda:None)
        self.assertFalse(w.edits)

    def test_compaction_keeps_complete_tool_exchanges(self):
        user = dict(role="user",content="this goal")
        last = [dict(role="assistant",tool_calls=[{"id":"latest"}]),
                dict(role="tool",tool_call_id="latest",content="done")]
        history = [dict(role="user",content="history"),dict(role="assistant",content="reply")]
        earlier = [dict(role="assistant",tool_calls=[{"id":"first"}]),
                   dict(role="tool",tool_call_id="first",content="x"*5000)]
        self.assertEqual(engine.compact([*history,user,*earlier,*last],2,500),[user,*last])

    def test_unrelated_test_cannot_claim_regression(self):
        w = Workspace(self.root)
        w.edit("lib.py","return 1","return 2")
        w.edit("tests/test_new.py","","def test_new(): assert True\n")
        state = dict(suite_runs=0, baseline={"failures":[]})
        with patch.object(runner,"verify",return_value=(0,"OK")), self.assertRaises(ValueError):
            forge.regression(w, self.opts, state)
        with patch.object(runner,"verify",return_value=(1,"FAILED tests/test_new.py::test_new")) as verify:
            forge.regression(w,self.opts,state)
            self.assertEqual(list(verify.call_args.args[0].edits), ["tests/test_new.py"])
            self.assertIn("lib.py", w.edits)

    def test_benchmark_cohort_and_missing_result(self):
        from cogbot.bench import pilot
        manifest = json.loads(pilot.v.FROZEN.read_text())
        cohort = pilot.cohort(manifest,20)
        self.assertEqual(len({c["instance_id"] for c in cohort}),20)
        self.assertEqual(len({c["repo"] for c in cohort}),10)
        self.assertEqual(sum(c["multiple"] for c in cohort),10)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            pilot.summarize(self.root,20)

    def test_local_read_timeout_and_wrapped_socket_error(self):
        import os
        import urllib.error
        local = "http://127.0.0.1:11434/v1"
        with patch.dict(os.environ, {"COGBOT_LOCAL_TIMEOUT":"321"}):
            self.assertEqual(providers.request_timeout(local, "/chat/completions", {}), 321)
            self.assertEqual(providers.request_timeout("https://example.org", "/chat/completions", {}), 120)
            self.assertEqual(providers.request_timeout(local, "/models", None), 20)
            with patch("urllib.request.build_opener") as opener:
                opener.return_value.open.side_effect = urllib.error.URLError(TimeoutError())
                with self.assertRaisesRegex(providers.ProviderTimeout,"321s"):
                    providers.request(local,"fixture",{})
                self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"],321)
                self.assertEqual(opener.return_value.open.call_count,1)
        with patch.dict(os.environ, {"COGBOT_LOCAL_TIMEOUT":"-5"}), self.assertRaises(ValueError):
            providers.request_timeout(local, "/chat/completions", {})

    def test_large_ollama_plan_is_single_structured_request(self):
        self.opts.provider = "ollama"
        self.put("large.py", "# padding\n"*800)
        work = Workspace(self.root)
        expected = [dict(ids=[1],action="change fee",files=["lib.py"],check="verify rate")]
        with patch.object(engine,"request",return_value=dict(role="assistant",content=json.dumps(expected))) as http:
            reply = autonomy.infer(work,self.opts,"plan",autonomy.PLAN+"\nFix fee","Fix fee")
            self.assertEqual(http.call_count,1)
            body = http.call_args.args[2]
            self.assertNotIn("tools", body)
            self.assertEqual(body["response_format"]["json_schema"]["schema"],autonomy.checklist(False))
            self.assertEqual(autonomy.plan(reply,["Fix fee"],work),expected)
            self.assertFalse(work.edits)

    def test_step_limit_retains_only_validated_autonomous_edits(self):
        self.opts.steps = 1
        work = Workspace(self.root)
        call = ("cog_edit","x",dict(path="lib.py",old="return 1",new="return 5"))
        with patch.object(engine,"chat_step",return_value=({},None,[call])):
            reply = autonomy.infer(work,self.opts,"code","Change fee","Change fee")
        self.assertIn("Verification required",reply)
        self.assertIn("return 5",work.edits["lib.py"])
        self.assertIn("return 1",(self.root/"lib.py").read_text())

    def test_full_suite_checkpoint_survives_later_regression(self):
        for case in ("recover", "check-fails", "targeted-only", "incomplete-review"):
            with self.subTest(case=case):
                work = Workspace(self.root)
                plan = [dict(ids=[1], action="change", files=[path], check="call")
                        for path in ("lib.py", "app.py")]
                state = dict(goal="Change the return value", requirements=["Change the return value"],
                             plan=plan, cursor=0, edits={}, review=[], issues=[], test=None)
                calls, reviews = [], []

                def infer(w, opts, mode, prompt, goal):
                    if mode == "plan":
                        reviews.append(w.edits.copy())
                        return json.dumps([dict(id=1, met=case != "incomplete-review", path="lib.py",
                                                evidence="L1", reason="inspect changed line")])
                    if state["cursor"] == 0:
                        w.edit("lib.py","return 1","return 2")
                        w.edit("app.py","print(old())","print(old() + 1)")
                    else:
                        w.edit("lib.py","return 2","return 3")
                        w.edit("app.py","print(old() + 1)","print(old() + 2)")
                    return "proposed"

                def verify(w, cmd, **kwargs):
                    good = "return 2" in w.edits["lib.py"] and "+ 1" in w.edits["app.py"]
                    calls.append((cmd[0], good))
                    return (int(not good or case == "check-fails" and cmd[0] == "ruff"), "status")

                with patch.object(autonomy,"infer",infer), patch.object(runner,"verify",verify), \
                        patch.object(project,"targeted",return_value=["quick"] if case == "targeted-only" else []):
                    autonomy.execute(work,self.opts,state,lambda:None,lambda:None)
                self.assertEqual(len(reviews),1)
                self.assertEqual(work.edits,reviews[0])
                self.assertEqual(work.edits,state["edits"])
                restored = case in ("recover","incomplete-review")
                self.assertEqual(bool(state.get("restored_step")),restored)
                self.assertEqual("return 2" in work.edits["lib.py"],restored)
                self.assertEqual(state["status"], "ready" if case == "recover" else "needs-review")
                if restored:
                    self.assertEqual(calls[-3:], [("python",True),("pyright",True),("ruff",True)])
                self.assertIn("return 1",(self.root/"lib.py").read_text())

    def test_truncated_calls_are_discarded_before_retry(self):
        work = Workspace(self.root)
        def response(value, reason):
            edit = dict(name="cog_edit", arguments=dict(path="lib.py",old="return 1",new=value))
            msg = dict(role="assistant", tool_calls=[dict(id="x",function=edit)])
            return dict(choices=[dict(finish_reason=reason,message=msg)])
        cut = response("return 99", "length")
        valid = response("return 2", "tool_calls")
        with patch.object(providers, "exchange",side_effect=[cut, valid, cut]) as calls:
            result = autonomy.infer(work,self.opts,"code","Change rate","Change rate")
        self.assertIn("Verification required",result)
        self.assertEqual(calls.call_count,3)
        self.assertIn("truncated",calls.call_args_list[1].args[3]["messages"][0]["content"])
        self.assertEqual(work.edits,{"lib.py":"def old(): return 2\n"})
        self.assertIn("return 1",(self.root/"lib.py").read_text())

    def test_output_limit_retry_is_bounded_and_filter_is_final(self):
        for reason, count in [("length",2), ("content_filter",1)]:
            work = Workspace(self.root)
            with patch.object(providers,"exchange",return_value={"choices":[dict(finish_reason=reason)]}) as h:
                with self.assertRaises(RuntimeError):
                    autonomy.infer(work,self.opts,"code","Change rate","Change rate")
            self.assertEqual(h.call_count,count)
            self.assertFalse(work.edits)
