"""Check the installed Windows handoff hooks with a disposable Codex profile and loopback model."""
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/childfix/storage"))
from smoke_storage import Model, write_config


class Capture(Model):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        request = json.loads(body)
        self.server.inputs.append(request.get("input", []))
        if self.server.force_compaction:
            self.server.force_compaction = False
            # Switch the preference after startup. Only the post-compaction hook
            # can supply the new guidance to the continuation of this same turn.
            pref("Brief")
            item = {"type": "function_call", "name": "update_plan", "call_id": "fixture-plan",
                    "arguments": json.dumps({"plan": [{"step": "Fixture", "status": "completed"}]})}
            events = [{"type": "response.created", "response": {"id": "fixture-first"}},
                      {"type": "response.output_item.done", "item": item},
                      {"type": "response.completed", "response": {"id": "fixture-first",
                       "usage": {"input_tokens": 20000, "output_tokens": 10, "total_tokens": 20010}}}]
            stream = "".join(f"data: {json.dumps(event)}\n\n" for event in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(stream)))
            self.end_headers()
            self.wfile.write(stream)
            return
        self.rfile = io.BytesIO(body)
        super().do_POST()


def run(*args, **kwargs):
    result = subprocess.run(args, cwd=work, env=env, capture_output=True,
                            encoding="utf-8", timeout=60, **kwargs)
    if result.returncode:
        raise RuntimeError(f"{args[:3]}: {result.stderr[-1000:]} {result.stdout[-800:]}")
    return result.stdout.strip()


with TemporaryDirectory(prefix="oedipus-handoffs-") as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Capture) as server:
    work = Path(tmp)
    home = work / "profile"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPENAI_", "CODEX_", "CHATGPT_", "AZURE_OPENAI_"))}
    env["CODEX_HOME"] = str(home)
    write_config(home, server.server_port)
    config = home / "config.toml"
    config.write_text(config.read_text().replace("plugins = false", "plugins = true"), encoding="utf-8")
    run("codex", "plugin", "marketplace", "add", str(ROOT))
    run("codex", "plugin", "add", "childfix@oedipus")
    version = json.loads((ROOT / "plugins/childfix/.codex-plugin/plugin.json").read_text())["version"]
    plugin = home / "plugins/cache/oedipus/childfix" / version

    def pref(mode):
        return run("powershell.exe", "-NoProfile", "-File", str(plugin / "Handoffs.ps1"), "-Mode", mode)

    def inventory():
        return json.loads(run("powershell.exe", "-NoProfile", "-File", str(plugin / "Get-HookSetup.ps1")))

    assert inventory()["handoffHooks"] == "needs-review"
    assert pref("Status") == "Unconfigured" and not pref("Emit")
    assert pref("scoped") == "Scoped"
    assert "fork_turns" in pref("Emit") and "worker reports" not in pref("Emit")
    assert pref("Brief") == pref("Brief") == "Brief" and "worker reports" in pref("Emit")

    # Trust only the two handoff declarations in this temporary profile. The installed
    # compatibility hook stays untrusted so the fixture cannot register a Windows task.
    with subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, cwd=work, env=env, text=True, encoding="utf-8") as app:
        try:
            def rpc(method, params, request_id):
                app.stdin.write(json.dumps({"method": method, "params": params, "id": request_id}) + "\n")
                app.stdin.flush()
                for line in app.stdout:
                    msg = json.loads(line)
                    if msg.get("id") == request_id:
                        return msg["result"]
                raise RuntimeError("app-server closed before reply")

            rpc("initialize", {"clientInfo": {"name": "handoff_test", "version": "1"},
                               "capabilities": {"experimentalApi": True}}, 1)
            rows = rpc("hooks/list", {"cwds": [str(work)]}, 2)["data"][0]["hooks"]
        finally:
            app.stdin.close()
            app.wait(timeout=10)
    hooks = [h for h in rows if h.get("pluginId") == "childfix@oedipus" and "'Handoffs.ps1'" in h["command"]]
    assert {h["eventName"] for h in hooks} == {"sessionStart", "subagentStart"}
    with config.open("a", encoding="utf-8") as f:
        for h in hooks:
            identity, content = h["currentHash"].split("/")
            f.write(f'\n[hooks.state.{json.dumps(h["key"])}]\ntrusted_hash = "{identity}"\n'
                    f'trusted_content_hash = "{content}"\n')
    states = inventory()
    assert states["handoffHooks"] == "trusted" and states["hook"] == "untrusted", states
    server.inputs = []
    server.force_compaction = False
    Thread(target=server.serve_forever, daemon=True).start()
    for mode in ("Brief", "Scoped", "Off"):
        assert pref(mode) == mode
        server.inputs.clear()
        run("codex", "exec", "--ephemeral", "--skip-git-repo-check", "Return fixture result.")
        assert server.inputs, "Loopback model received no request"
        context = json.dumps(server.inputs[0])
        assert ("For authorized delegation" in context) == (mode != "Off"), mode
        assert ("Keep worker reports" in context) == (mode == "Brief"), mode
    guide = (plugin / "skills/setup/compaction.md").read_text(encoding="utf-8")
    styles = re.findall(r"```text\n(\[ChildFix compact style: .*?)\n```", guide, flags=re.S)
    assert len(styles) == 2
    for setting, style in zip(("compact_prompt", "experimental_compact_prompt_file"), styles):
        prompt = "Keep the original project's exact acceptance tests and approvals.\n\n" + style
        value = prompt
        if setting == "experimental_compact_prompt_file":
            path = work / "fixture compaction.md"
            path.write_text(prompt, encoding="utf-8")
            value = str(path)
        pref("Scoped")
        server.inputs.clear()
        server.force_compaction = True
        events = run("codex", "exec", "--ephemeral", "--skip-git-repo-check", "--json",
                     "-c", "model_auto_compact_token_limit=12000", "-c", setting + "=" + json.dumps(value),
                     "Check fixture continuation.")
        assert len(server.inputs) >= 3, (len(server.inputs), events[-1200:])
        assert "Keep worker reports" not in json.dumps(server.inputs[0])
        assert any(part.get("text", "").replace("\r\n", "\n") == prompt for items in server.inputs[1:-1] for item in items
                   for part in item.get("content", []) if isinstance(part, dict)), setting
        assert "Keep worker reports" in json.dumps(server.inputs[-1]), events[-1200:]
    server.shutdown()
    print("Installed hook trust, all handoff modes, both summarizer prompts and same-turn restoration passed.")
