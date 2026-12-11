"""Verify the public installer and signed update using only synthetic Codex state."""
import json
import os
from pathlib import Path
import subprocess as sp
import tempfile

with tempfile.TemporaryDirectory(prefix="oedipus-distribution-") as tmp:
    env = dict(os.environ, CODEX_HOME=tmp)
    def run(*args):
        p = sp.run(args, env=env, capture_output=True, text=True, timeout=90)
        if p.returncode:
            raise RuntimeError(f"{args[:3]}: {p.stderr[-1100:]} {p.stdout[-500:]}")
        return p.stdout.strip()

    run("codex", "plugin", "marketplace", "add", "ggrande/oedipus", "--ref", "main")
    market = Path(tmp, ".tmp", "marketplaces", "oedipus")
    run("git","-C",str(market),"fetch","--depth=1","origin","b78abf43fbe1a7238dac6a01be753a1478965fe1")
    run("git","-C",str(market),"checkout","--detach","FETCH_HEAD")
    run("codex","plugin","add","childfix@oedipus")
    def installed():
        rows=json.loads(run("codex","plugin","list","--marketplace","oedipus","--json"))
        return [(p["version"],p["enabled"]) for p in rows["installed"]]
    assert installed()==[("0.2.0-preview.1",True)],installed()
    cmd=r"""
$ErrorActionPreference='Stop'
. .\plugins\childfix\Compatibility.ps1
$remote=(Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/ggrande/oedipus/codex/childfix-plugin/plugins/childfix/catalog.signed.json').Content
$c=Read-ChildFixCatalog $remote (Get-Content -Raw -LiteralPath '.\plugins\childfix\publisher.json')
$commit=Get-ChildFixUpdateCommit $c 1
if (!$commit) { throw 'No published generation to test' }
Sync-ChildFixPlugin (Get-Command codex.exe).Source $commit
"""
    run("powershell.exe","-NoProfile","-Command",cmd)
    version=json.loads(Path("plugins/childfix/.codex-plugin/plugin.json").read_text())["version"]
    assert installed()==[(version,True)],installed()
    plugin = Path(tmp, "plugins", "cache", "oedipus", "childfix", version)
    manifest = json.loads((plugin / ".codex-plugin/plugin.json").read_text())
    assert (plugin / manifest["extensions"]["com.openai"]["onboardingSkill"]).is_file()
    setup = json.loads(run("powershell.exe", "-NoProfile", "-File", str(plugin / "Get-HookSetup.ps1")))
    assert setup["hook"] == "untrusted", setup
    assert setup["handoffHooks"] == "needs-review", setup
    preference = plugin / "Handoffs.ps1"
    assert run("powershell.exe", "-NoProfile", "-File", str(preference)) == "Unconfigured"
    assert run("powershell.exe", "-NoProfile", "-File", str(preference), "-Mode", "Emit") == ""
    run("codex","plugin","remove","childfix@oedipus")
    run("codex","plugin","marketplace","remove","oedipus")
    print(f"GitHub install, signed catalog verification, preview.1 to {version} update and removal passed.")

