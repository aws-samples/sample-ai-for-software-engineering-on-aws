"""setup.sh, cleanup.sh and their helpers, without touching the Kiro Crew on this machine: a temporary HOME, a temporary
install record, a stand-in kcapi.sh that answers from a JSON file and logs every call, and a stand-in docker.

    python3 -m pytest -q scripts/tests
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

SAMPLE = Path(__file__).resolve().parents[2]
SCRIPTS = SAMPLE / "scripts"
EXPERTS = {"robot-developer": "aidlc-developer-agent", "robot-architect": "aidlc-architect-agent",
           "robot-quality": "aidlc-quality-agent", "robot-architecture-reviewer": "aidlc-architecture-reviewer-agent"}
MEMBERS = list(EXPERTS)

KCAPI = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
status = args[:1] == ["--status"]  # kcapi.sh --status: the HTTP status only
args = args[1:] if status else args
method, path = args[0], args[1]
with open(os.environ["FAKE_KC_LOG"], "a") as f:
    f.write(json.dumps(args) + "\\n")
answers = json.load(open(os.environ["FAKE_KC"]))
if "up" in answers and path not in answers["up"]:  # the owner API refuses this shell: no token
    print("kcapi: could not mint a token", file=sys.stderr)
    sys.exit(1)
gets = sum(json.loads(ln) == ["GET", path] for ln in open(os.environ["FAKE_KC_LOG"]))  # this one included
# POST <path>/uninstall and DELETE <path> both remove it; "refuse" answers them while it stays, "code" says what the
# status is (a Kiro Crew without that route answers a 405)
target = path[: -len("/uninstall")] if method == "POST" and path.endswith("/uninstall") else \\
    path if method == "DELETE" else None
refused = target is not None and target in answers.get("refuse", [])
code = answers.get("code", {}).get(f"{method} {path}", 409 if refused else 200)
# Kiro Crew answers with an error: every time (fail), or the Nth GET of that path (fail_get)
if path in answers.get("fail", []) or gets in answers.get("fail_get", {}).get(path, []):
    print("500" if status else json.dumps({"error": "the stand-in fails this"}))
elif method == "GET":
    print(("404" if answers.get(path, {"error": "not found"}) == {"error": "not found"} else "200") if status
          else json.dumps(answers.get(path, {"error": "not found"})))
elif target is not None and not refused and 200 <= code < 300:  # gone from the list that holds it
    if target in answers:
        answers[target] = {"error": "not found"}
    base, key = target.rsplit("/", 1)
    for k, v in (answers.get(base) or {}).items():
        answers[base][k] = [r for r in v if r != key
                            and not (isinstance(r, dict) and key in (r.get("name"), r.get("id")))]
    json.dump(answers, open(os.environ["FAKE_KC"], "w"))
    print(code if status else json.dumps({"ok": True}))
else:
    a = answers.get(f"{method} {path}", {"error": "the stand-in refuses this"})
    print(code if status else a if isinstance(a, str) else json.dumps(a))  # a string: a body that is not JSON
"""
# the kirocrew program: `token` prints a link URL as `kirocrew token` does, with a made-up token
KIROCREW = """#!/bin/sh
[ -n "$FAKE_KIROCREW_LOG" ] && echo "$0 $*" >> "$FAKE_KIROCREW_LOG"
[ "$1" = token ] && echo "http://localhost:5476?token=alice-link-token"
exit 0
"""
UNAME = '#!/bin/sh\n[ "$1" = -s ] && { echo Linux; exit 0; }\nexec /usr/bin/uname "$@"\n'  # a Linux host's


def run_py(*args, env=None):
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, env=env, check=False)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A HOME, an install record and stand-ins for kcapi.sh, docker and the kirocrew program."""
    h = tmp_path / "home"
    h.mkdir()
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "kcapi").write_text(KCAPI, encoding="utf-8")
    (bin_ / "docker").write_text("#!/bin/sh\n[ \"$1\" = version ] && echo 27.0 ; exit 0\n", encoding="utf-8")
    (bin_ / "kirocrew").write_text(KIROCREW, encoding="utf-8")
    node = "#!/bin/sh\n[ \"$1\" = -v ] && echo v22.0.0 || echo 22\n"  # a node 22 that builds nothing
    (bin_ / "node").write_text(node, encoding="utf-8")
    for p in bin_.iterdir():
        p.chmod(0o755)
    env = {**os.environ, "HOME": str(h), "PATH": f"{bin_}:{os.environ['PATH']}",
           "RB1_KCAPI": str(bin_ / "kcapi"), "RB1_KIROCREW_BIN": str(bin_ / "kirocrew"),
           "RB1_INSTALL_STATE": str(tmp_path / "install-state.json"),
           "FAKE_KC": str(tmp_path / "kc.json"), "FAKE_KC_LOG": str(tmp_path / "kc.log")}
    return {"home": h, "env": env, "state": tmp_path / "install-state.json", "kc": tmp_path / "kc.json",
            "log": tmp_path / "kc.log", "tmp": tmp_path}


def crew(rig, apps=None, agents=(), workspaces=(), sources=(), trusted=(), **more):
    rig["kc"].write_text(json.dumps({
        "/api/health": {"ok": True}, "/api/version": {"version": "0.12.0-test"},
        "/api/apps/rb1-team": apps or {"error": "not found"},
        "/api/apps/rb1-team/runs": {"runs": []},  # the app's runs (the board's list): none
        "/api/agents": {"agents": list(agents)}, "/api/workspaces": {"workspaces": list(workspaces)},
        "/api/knowledge/sources": {"sources": list(sources)},
        "/api/security/trusted-apps": {"apps": list(trusted)}, **more}), encoding="utf-8")


def calls(rig):
    return [json.loads(ln) for ln in rig["log"].read_text().splitlines()] if rig["log"].exists() else []


def test_state_records_lists_once_each(home):
    env = home["env"]
    assert run_py(SCRIPTS / "state.py", "has", "created", "app", env=env).returncode == 1
    for v in ("app", "app", "workspace"):
        assert run_py(SCRIPTS / "state.py", "add", "created", v, env=env).returncode == 0
    assert run_py(SCRIPTS / "state.py", "has", "created", "app", env=env).returncode == 0
    assert run_py(SCRIPTS / "state.py", "list", "created", env=env).stdout.split() == ["app", "workspace"]
    assert json.loads(home["state"].read_text()) == {"created": ["app", "workspace"]}
    assert run_py(SCRIPTS / "state.py", "list", "members", env=env).stdout.strip() == ""
    assert run_py(SCRIPTS / "state.py", "empty", env=env).returncode == 1
    assert run_py(SCRIPTS / "state.py", "remove", "created", "app", env=env).returncode == 0
    assert json.loads(home["state"].read_text()) == {"created": ["workspace"]}
    assert run_py(SCRIPTS / "state.py", "remove", "created", env=env).returncode == 0
    assert json.loads(home["state"].read_text()) == {}
    assert run_py(SCRIPTS / "state.py", "empty", env=env).returncode == 0
    assert run_py(SCRIPTS / "state.py", "drop", "x", env=env).returncode == 2


def test_the_templates_are_the_four_experts_with_the_rb1_note(tmp_path):
    out = tmp_path / "tpl"
    r = run_py(SAMPLE / "agents" / "kiro-crew" / "make_templates.py", SAMPLE / "vendor" / "aidlc-workflows" / "agents",
               out, "/opt/kirocrew")
    assert r.returncode == 0 and r.stdout.startswith("4 templates")
    assert sorted(p.stem for p in out.glob("*.json")) == sorted(f"{m}-agent" for m in MEMBERS)  # not a member's name
    for name in MEMBERS:
        t = json.loads((out / f"{name}-agent.json").read_text(encoding="utf-8"))
        assert t["name"] == f"{name}-agent" and t["description"].startswith("Robot ") and " · AI-DLC " in t["description"]
        # of Kiro Crew's own server only its knowledge search, not the whole server (deploys, workflows, messages)
        assert t["tools"] == t["allowedTools"] == ["fs_read", "fs_write", "execute_bash",
                                                   "@kirocrew-core/local_knowledge_search"]
        assert t["mcpServers"] == {"kirocrew-core": {"command": "/opt/kirocrew", "args": ["mcp-core"]}}
        official = (SAMPLE / "vendor" / "aidlc-workflows" / "agents" / f"{EXPERTS[name]}.md").read_text(encoding="utf-8")
        body = official.split("---", 2)[2].replace("{{HARNESS_DIR}}", "aidlc/official").strip()
        assert t["prompt"].startswith(body) and "{{HARNESS_DIR}}" not in t["prompt"]
        assert "来源「rb1」" in t["prompt"] and "local_knowledge_search" in t["prompt"]
        assert "--trust-all-tools" not in json.dumps(t)
        # the bypass hook, in the array form both engines load, and V3's permissions next to V2's allowedTools
        assert [h["matcher"] for h in t["hooks"]] == ["shell", "write"]
        assert all(h["trigger"] == "PreToolUse" and h["action"]["type"] == "command"
                   and h["action"]["command"].startswith("python3 -I ") and h["action"]["command"].endswith("|| exit 2")
                   and h["action"]["command"].split()[2].endswith("agents/hooks/guard.py") for h in t["hooks"])
        assert {(r["capability"], r["effect"]) for r in t["permissions"]["rules"]} == {
            ("fs_read", "allow"), ("fs_write", "allow"), ("shell", "allow"), ("skill", "allow"), ("mcp", "allow")}
        assert [r.get("match") for r in t["permissions"]["rules"] if r["capability"] == "mcp"] == [
            ["kirocrew-core/local_knowledge_search"]]
    assert run_py(SAMPLE / "agents" / "kiro-crew" / "make_templates.py", out).returncode == 2


def test_the_vendored_definitions_are_unmodified_copies():
    vendored = SAMPLE / "vendor" / "aidlc-workflows"
    upstream = SAMPLE.parents[1] / "agent-team-on-kiro-crew" / "vendor" / "aidlc-workflows"
    if not upstream.is_dir():
        pytest.skip("the agent-team sample is not beside this one")
    assert sorted(p.name for p in (vendored / "agents").iterdir()) == sorted(f"{e}.md" for e in EXPERTS.values())
    for rel in ["LICENSE", *(f"agents/{e}.md" for e in EXPERTS.values())]:
        assert (vendored / rel).read_bytes() == (upstream / rel).read_bytes(), rel


def test_a_template_with_the_same_name_is_backed_up_once_and_put_back(home):
    env, tmp = home["env"], home["tmp"]
    built, agents, backup = tmp / "built", home["home"] / ".kiro" / "agents", home["home"] / ".kiro" / "agents" / ".bk"
    r = run_py(SAMPLE / "agents" / "kiro-crew" / "make_templates.py", SAMPLE / "vendor" / "aidlc-workflows" / "agents",
               built, "/opt/kirocrew")
    assert r.returncode == 0
    agents.mkdir(parents=True)
    theirs = '{"name": "robot-developer-agent", "prompt": "another sample\'s"}\n'
    (agents / "robot-developer-agent.json").write_text(theirs, encoding="utf-8")  # e.g. one a person wrote
    same = (built / "robot-quality-agent.json").read_text(encoding="utf-8")
    (agents / "robot-quality-agent.json").write_text(same, encoding="utf-8")  # already there, identical: not setup's
    (agents / "other-agent.json").write_text("{}\n", encoding="utf-8")

    plan = run_py(SCRIPTS / "templates.py", "plan", built, agents, backup, env=env)
    assert plan.returncode == 0 and not backup.exists() and not home["state"].exists()  # a plan changes nothing
    assert (agents / "robot-developer-agent.json").read_text() == theirs
    first = run_py(SCRIPTS / "templates.py", "install", built, agents, backup, env=env).stdout.splitlines()
    assert plan.stdout.splitlines() == first
    assert "= robot-quality-agent (unchanged)" in first and "+ robot-architect-agent" in first
    assert any(ln.startswith("~ robot-developer-agent: exists with other content, backed up") for ln in first)
    assert (backup / "robot-developer-agent.json").read_text() == theirs
    assert (agents / "robot-developer-agent.json").read_text() == (built / "robot-developer-agent.json").read_text()
    state = json.loads(home["state"].read_text())
    assert sorted(state["templates"]) == ["robot-architect-agent", "robot-architecture-reviewer-agent"]
    assert state["backed_up"] == ["robot-developer-agent"]

    again = run_py(SCRIPTS / "templates.py", "install", built, agents, backup, env=env).stdout.splitlines()
    assert all(ln.endswith("(unchanged)") for ln in again) and json.loads(home["state"].read_text()) == state
    (agents / "robot-developer-agent.json").write_text('{"edited": true}\n', encoding="utf-8")
    assert "~ robot-developer-agent (updated)" in run_py(SCRIPTS / "templates.py", "install", built, agents, backup,
                                                         env=env).stdout  # the backup of theirs is kept, not this
    assert (backup / "robot-developer-agent.json").read_text() == theirs

    gone = run_py(SCRIPTS / "templates.py", "remove", agents, backup, env=env).stdout.splitlines()
    assert sorted(gone) == ["- robot-architect-agent", "- robot-architecture-reviewer-agent", "< robot-developer-agent (put back)"]
    assert sorted(p.name for p in agents.iterdir()) == ["other-agent.json", "robot-developer-agent.json", "robot-quality-agent.json"]
    assert (agents / "robot-developer-agent.json").read_text() == theirs and not backup.exists()


def test_a_template_an_earlier_setup_wrote_under_an_old_name_goes(home):
    env, tmp = home["env"], home["tmp"]
    built, agents, backup = tmp / "built", home["home"] / ".kiro" / "agents", home["home"] / ".kiro" / "agents" / ".bk"
    assert run_py(SAMPLE / "agents" / "kiro-crew" / "make_templates.py", SAMPLE / "vendor" / "aidlc-workflows" / "agents",
                  built, "/opt/kirocrew").returncode == 0
    agents.mkdir(parents=True)
    for old in ("robot-developer", "rb1-old-quality"):  # names earlier versions of setup used, recorded as its own
        (agents / f"{old}.json").write_text("{}\n", encoding="utf-8")
        run_py(SCRIPTS / "state.py", "add", "templates", old, env=env)
    (agents / "robot-quality.json").write_text("{}\n", encoding="utf-8")  # not recorded: not setup's, stays
    plan = run_py(SCRIPTS / "templates.py", "plan", built, agents, backup, env=env).stdout.splitlines()
    assert "- robot-developer (no longer used by the team)" in plan and (agents / "robot-developer.json").exists()
    out = run_py(SCRIPTS / "templates.py", "install", built, agents, backup, env=env).stdout.splitlines()
    assert out == plan and "- rb1-old-quality (no longer used by the team)" in out
    assert not (agents / "robot-developer.json").exists() and not (agents / "rb1-old-quality.json").exists()
    assert (agents / "robot-quality.json").exists() and (agents / "robot-developer-agent.json").exists()


@pytest.mark.skipif(platform.system() not in ("Darwin", "Linux"), reason="setup.sh runs on macOS and Linux")
def test_setup_dry_run_says_what_it_would_do_and_writes_nothing(home):
    crew(home)
    r = subprocess.run(["bash", str(SAMPLE / "setup.sh"), "--dry-run"], capture_output=True, text=True, env=home["env"])
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout
    assert "Kiro Crew 0.12.0-test" in out and "would build the board and install the app rb1-team" in out
    assert "would record this folder in" in out and "data/sample.json" in out
    assert "+ robot-architect-agent" in out and "would add it (" in out
    assert "workspace" not in out.split("[3/5]")[1].split("[4/5]")[0] and "members" not in out  # no members (D6)
    for line in ("docker build -t rb1-build reference-project/tools/", "docker build -t rb1-twin twin/tools/",
                 "docker build -t rb1-twin-fidelity twin/fidelity/",  # fidelity and twin run in it, on rb1-twin
                 "docker build -t rb1-board -f bench/tools/Dockerfile bench/tools/", "python3 bench/console.py --lang zh"):
        assert line in out, line
    assert "Dry run: nothing was changed." in out
    assert {c[0] for c in calls(home)} == {"GET"}  # read only
    assert not home["state"].exists() and not (home["home"] / ".kiro").exists() and not (home["home"] / "workplace").exists()

    crew(home, apps={"name": "rb1-team"}, sources=[{"name": "rb1"}])
    again = subprocess.run(["bash", str(SAMPLE / "setup.sh"), "--dry-run"], capture_output=True, text=True, env=home["env"]).stdout
    assert "would update the app rb1-team in place" in again
    assert again.count(" exists\n") == 1  # the knowledge source


def test_cleanup_dry_run_lists_exactly_what_setup_recorded(home):
    crew(home)
    env, sh = home["env"], ["bash", str(SAMPLE / "cleanup.sh"), "--dry-run"]
    first = subprocess.run(sh, capture_output=True, text=True, env=env)
    assert first.returncode == 0 and "nothing: setup.sh has recorded nothing in this folder" in first.stdout
    assert "docker image rm rb1-build rb1-twin-fidelity rb1-twin rb1-board" in first.stdout
    assert "rm -rf ~/.rb1-bench" in first.stdout
    assert "rm -rf ~/workplace/robot-bench" in first.stdout and "vstatd" not in first.stdout  # the in-vehicle app's names: never this script's
    assert (f"rm -rf {env['HOME']}/workplace/rb1-team/server   # servers mode (app/README): its venv, configs, work"
            " tree and the servers' state") in first.stdout  # setup.sh does not make it, so cleanup.sh leaves it
    for key, value in (("created", "workspace"), ("created", "team_home"), ("members", "robot-quality"),
                       ("templates", "robot-architect"), ("backed_up", "robot-developer")):
        run_py(SCRIPTS / "state.py", "add", key, value, env=env)
    out = subprocess.run(sh, capture_output=True, text=True, env=env).stdout
    listed = [ln.strip() for ln in out.split("This removes what setup.sh created here:")[1].split("(dry run")[0].splitlines() if ln.strip().startswith("- ")]
    home_ = env["HOME"]
    assert listed == ["- 1 Kiro Crew members, those still in the workspace rb1: robot-quality",
                      f"- the Kiro Crew workspace rb1, if it still points to {home_}/workplace/rb1",
                      f"- 1 agent templates in {home_}/.kiro/agents/: robot-architect",
                      "- and puts back 1 agent templates it replaced: robot-developer",
                      f"- the knowledge copy in {home_}/workplace/rb1/knowledge: every file at a path knowledge/"
                      " has, whatever it holds now"]  # team_home recorded with no file list: an earlier setup's copy
    assert "the app rb1-team" not in out and "(dry run: nothing removed)" in out
    for missing in ("rb1-build", "~/.rb1-bench", "「AI-DLC 团队」", "~/.npm"):  # left, and said so
        assert missing in out, missing
    assert "whatever it holds now" in out  # an earlier setup's copy: no record of the files
    assert calls(home) == []  # a dry run asks Kiro Crew nothing

    home["state"].unlink()
    for value in ("trust", "consent", "ui_dist"):
        run_py(SCRIPTS / "state.py", "add", "created", value, env=env)
    run_py(SCRIPTS / "state.py", "add", "found", "app", env=env)  # installed before setup: it stays
    out = subprocess.run(sh, capture_output=True, text=True, env=env).stdout
    assert "nothing of the app rb1-team itself: it was installed before setup.sh and stays" in out
    assert "keeps the session-approval consent setup.sh sent" in out
    assert "the app rb1-team's entry in Kiro Crew's trusted apps, which setup.sh added" in out
    assert "app/ui/dist (setup.sh built the board), once the app is gone" in out and "node_modules (" not in out


def knowledge_tree(root):
    for rel, text in (("a.md", "a\n"), ("facts/b.yaml", "b: 1\n"), ("tools/check.py", "x\n"), (".DS_Store", "")):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_the_knowledge_copy_never_replaces_or_deletes_a_file_setup_did_not_write(home):
    env, src = home["env"], knowledge_tree(home["tmp"] / "knowledge")
    team = home["home"] / "workplace" / "rb1"
    dst = team / "knowledge"
    k = lambda *a: run_py(SCRIPTS / "knowledge.py", *a, src, dst, env=env)  # noqa: E731

    assert k("plan").returncode == 0 and not dst.exists() and not home["state"].exists()
    assert k("install").returncode == 0
    assert sorted(p.relative_to(dst).as_posix() for p in dst.rglob("*") if p.is_file()) == ["a.md", "facts/b.yaml"]
    state = json.loads(home["state"].read_text())
    assert state["created"] == ["team_home", "knowledge_dir"]
    assert sorted(state["knowledge_files"]) == ["a.md", "facts/b.yaml"]

    (dst / "alice-notes.md").write_text("mine\n", encoding="utf-8")  # added after setup
    (dst / "a.md").write_text("edited by alice\n", encoding="utf-8")
    r = k("install")  # an edited copy stops it: nothing is changed
    assert r.returncode == 1 and "a.md" in r.stderr and (dst / "a.md").read_text() == "edited by alice\n"
    (dst / "a.md").write_text("a\n", encoding="utf-8")
    (src / "facts" / "b.yaml").unlink()  # the scenario no longer has it: the unchanged copy goes
    (src / "c.md").write_text("c\n", encoding="utf-8")
    assert k("install").returncode == 0 and not (dst / "facts").exists() and (dst / "c.md").exists()
    assert (dst / "alice-notes.md").read_text() == "mine\n"

    (dst / "c.md").write_text("alice changed it\n", encoding="utf-8")
    out = k("remove").stdout
    assert "- 1 files of the knowledge copy" in out and f"! kept {dst / 'c.md'}: changed since setup copied it" in out
    assert f"! kept {dst}: it holds files setup did not copy there" in out
    assert sorted(p.name for p in dst.iterdir()) == ["alice-notes.md", "c.md"]
    assert "knowledge_files" not in json.loads(home["state"].read_text())


def test_a_knowledge_folder_that_was_there_before_setup_is_not_overwritten(home):
    env, src = home["env"], knowledge_tree(home["tmp"] / "knowledge")
    dst = home["home"] / "workplace" / "rb1" / "knowledge"
    dst.mkdir(parents=True)
    (dst / "a.md").write_text("alice's own a.md\n", encoding="utf-8")
    (dst / "other.md").write_text("alice's\n", encoding="utf-8")
    r = run_py(SCRIPTS / "knowledge.py", "install", src, dst, env=env)
    assert r.returncode == 1 and "  a.md" in r.stderr and not home["state"].exists()
    assert sorted(p.name for p in dst.iterdir()) == ["a.md", "other.md"]
    (dst / "a.md").unlink()
    assert run_py(SCRIPTS / "knowledge.py", "install", src, dst, env=env).returncode == 0
    assert "created" not in json.loads(home["state"].read_text())  # the folders were there: not setup's
    out = run_py(SCRIPTS / "knowledge.py", "remove", src, dst, env=env).stdout
    assert "- 2 files" in out and sorted(p.name for p in dst.iterdir()) == ["other.md"]


def test_an_earlier_setups_copy_is_taken_as_setups_where_the_scenario_has_the_file(home):
    env, src = home["env"], knowledge_tree(home["tmp"] / "knowledge")
    dst = home["home"] / "workplace" / "rb1" / "knowledge"
    dst.mkdir(parents=True)
    (dst / "a.md").write_text("an older a.md\n", encoding="utf-8")  # an earlier setup's copy, with no file record
    (dst / "alice.md").write_text("mine\n", encoding="utf-8")
    run_py(SCRIPTS / "state.py", "add", "created", "team_home", env=env)
    assert run_py(SCRIPTS / "knowledge.py", "install", src, dst, env=env).returncode == 0
    assert (dst / "a.md").read_text() == "a\n" and (dst / "alice.md").exists()
    assert sorted(json.loads(home["state"].read_text())["knowledge_files"]) == ["a.md", "facts/b.yaml"]


def test_install_team_records_the_knowledge_source_and_its_id_before_it_confirms(home):
    sources = []
    crew(home, sources=sources, **{"POST /api/knowledge/sources": {"source": {"id": "k9", "name": "rb1"}}})
    r = subprocess.run(["bash", str(SCRIPTS / "install-team.sh")], capture_output=True, text=True, env=home["env"])
    assert r.returncode == 1 and "error:" in r.stderr  # the stand-in refuses the confirm
    state = json.loads(home["state"].read_text())
    assert "knowledge" in state["created"] and state["knowledge_id"] == ["k9"]
    assert ["POST", "/api/knowledge/sources/k9/confirm", "{}"] in calls(home)


def run_cleanup(rig):
    return subprocess.run(["bash", str(SAMPLE / "cleanup.sh")], input="remove\n", capture_output=True, text=True,
                          env=rig["env"])


def test_cleanup_removes_only_what_is_still_setups_and_keeps_the_record_when_a_step_fails(home):
    env, h = home["env"], home["home"]
    knowledge = h / "workplace" / "rb1" / "knowledge"
    assert run_py(SCRIPTS / "knowledge.py", "install", SAMPLE / "knowledge", knowledge, env=env).returncode == 0
    for key, value in (("created", "app"), ("created", "sample_record"), ("created", "trust"),
                       ("created", "workspace"), ("created", "knowledge"), ("knowledge_id", "k1"),
                       ("members", "robot-quality"), ("members", "robot-developer")):
        run_py(SCRIPTS / "state.py", "add", key, value, env=env)
    app_data = h / ".kiro" / "crew" / "apps" / "rb1-team" / "data"
    app_data.mkdir(parents=True)
    (app_data / "runs.json").write_text("{}\n", encoding="utf-8")
    crew(home, apps={"name": "rb1-team"}, trusted=["rb1-team", "other-app"],
         agents=[{"name": "robot-quality", "kiro_agent": "robot-quality", "workspace": "rb1"},
                 {"name": "robot-developer", "kiro_agent": "robot-developer", "workspace": "alice"}],
         sources=[{"id": "k2", "name": "rb1", "uri": str(knowledge)}],  # re-created by alice: not setup's
         workspaces=[{"name": "rb1", "path": "/Users/alice/elsewhere"}],
         refuse=["/api/agents/robot-quality"],  # Kiro Crew answers the DELETE, but the member is still listed
         **{"POST /api/apps/rb1-team/sessions/cleanup": {"ok": True, "sessions": 3, "folders": 1,
                                                             "kept_runs": ["r1"]}})  # an older app ignores "all"

    first = run_cleanup(home)
    assert first.returncode == 1, first.stdout + first.stderr
    assert "the app's sessions were not all removed" in first.stdout and "Not everything was removed" in first.stdout
    assert "member robot-quality not removed" in first.stdout and "run setup.sh to update it" in first.stdout
    log = calls(home)
    assert ["POST", "/api/apps/rb1-team/sessions/cleanup", '{"all": true}'] in log
    deleted = [c[1] for c in log if c[0] == "DELETE"]
    assert deleted == ["/api/agents/robot-quality"]  # not the app (its sessions are still there), nor alice's
    state = json.loads(home["state"].read_text())
    assert state == {"created": ["app", "sample_record", "trust"], "members": ["robot-quality"]}  # what is left
    assert (app_data / "runs.json").exists() and not knowledge.exists()

    answers = json.loads(home["kc"].read_text())
    answers["POST /api/apps/rb1-team/sessions/cleanup"] = {"ok": True, "sessions": 3, "folders": 1, "failed": 0,
                                                              "kept_runs": []}
    answers["refuse"] = []
    home["kc"].write_text(json.dumps(answers), encoding="utf-8")
    second = run_cleanup(home)
    assert second.returncode == 0, second.stdout + second.stderr
    for line in ("app removed", "trust removed", "member robot-quality removed"):
        assert line in second.stdout, line
    deleted = [c[1] for c in calls(home)[len(log):] if c[0] == "DELETE"]
    assert deleted == ["/api/security/trusted-apps/rb1-team", "/api/agents/robot-quality"]
    assert ["POST", "/api/apps/rb1-team/uninstall", "{}"] in calls(home)[len(log):]  # the app's own route
    assert json.loads(home["kc"].read_text())["/api/security/trusted-apps"]["apps"] == ["other-app"]
    assert not home["state"].exists() and not app_data.parent.exists()


@pytest.fixture
def root(tmp_path):
    """This scenario's folder for setup.sh and cleanup.sh to run in: their own copies, the rest linked, an empty app/ui
    and a stand-in app/scripts/dev-install.sh, so that neither builds the board nor removes app/ui/ here."""
    r = tmp_path / "root"
    (r / "app" / "scripts").mkdir(parents=True)
    (r / "app" / "ui").mkdir()
    for name in ("setup.sh", "cleanup.sh"):
        shutil.copyfile(SAMPLE / name, r / name)
    for name in ("scripts", "agents", "vendor", "knowledge"):
        (r / name).symlink_to(SAMPLE / name)
    dev = r / "app" / "scripts" / "dev-install.sh"
    dev.write_text("#!/bin/sh\necho '{\"started\": true}'\n", encoding="utf-8")
    dev.chmod(0o755)
    return r


def sh(rig, root, script, *args, answer="remove\n"):
    return subprocess.run(["bash", str(root / script), *args], input=answer, capture_output=True, text=True,
                          env=rig["env"])


def record(rig, *pairs):
    for key, value in pairs:
        run_py(SCRIPTS / "state.py", "add", key, value, env=rig["env"])


def app_data(rig):
    d = rig["home"] / ".kiro" / "crew" / "apps" / "rb1-team" / "data"
    d.mkdir(parents=True)
    (d / "runs.json").write_text("{}\n", encoding="utf-8")
    return d


def changes(rig):
    return [c for c in calls(rig) if c[0] != "GET"]


def test_cleanup_stops_and_keeps_everything_when_the_owner_api_refuses_this_shell(home, root):
    data = app_data(home)
    record(home, ("created", "app"), ("created", "sample_record"), ("created", "consent"),
           ("members", "robot-quality"), ("created", "workspace"))
    before = home["state"].read_text()
    crew(home, apps={"name": "rb1-team"}, up=["/api/health"])  # Kiro Crew runs; this shell gets no token
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "refused this shell as the dashboard owner" in r.stdout
    assert home["state"].read_text() == before and (data / "runs.json").exists()
    assert changes(home) == []


def test_cleanup_keeps_the_app_its_data_and_its_trust_while_kiro_crew_does_not_say_whether_they_are_there(home, root):
    data = app_data(home)
    record(home, ("created", "app"), ("created", "sample_record"), ("created", "consent"))
    crew(home, apps={"name": "rb1-team"}, fail=["/api/apps/rb1-team"])
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Kiro Crew did not say whether the app rb1-team is installed" in r.stdout
    assert json.loads(home["state"].read_text())["created"] == ["app", "sample_record", "consent"]
    assert (data / "runs.json").exists() and changes(home) == []  # no sessions/cleanup, no uninstall

    home["state"].unlink()  # an app installed before setup: its trust entry and the board's build
    record(home, ("found", "app"), ("created", "trust"), ("created", "ui_dist"))
    (root / "app" / "ui" / "dist").mkdir()
    crew(home, apps={"name": "rb1-team"}, trusted=["rb1-team"],
         fail=["/api/security/trusted-apps"])  # the app answers: cleanup goes on to its trusted apps
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Kiro Crew did not list its trusted apps" in r.stdout
    # the app stays installed and runs from this folder: app/ui/dist stays, and cleanup stops knowing about it
    assert json.loads(home["state"].read_text()) == {"created": ["trust"]}
    assert "kept app/ui/dist" in r.stdout
    assert (root / "app" / "ui" / "dist").is_dir() and changes(home) == []


def test_cleanup_exits_1_and_keeps_the_record_when_kiro_crew_is_not_running(home, root):
    record(home, ("created", "app"), ("members", "robot-quality"))
    before = home["state"].read_text()
    crew(home, up=[])
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1 and "Kiro Crew is not running" in r.stdout
    assert home["state"].read_text() == before and changes(home) == []


def sign_in_gateway(rig):
    """Kiro Crew LTS signed out: its sign-in gateway answers /api/health and a 404 to every other path, and kcapi.sh,
    with an old cookie in its jar, prints that 404 body and exits 0"""
    rig["kc"].write_text(json.dumps({"/api/health": {"ok": True}}), encoding="utf-8")


def test_cleanup_removes_nothing_while_kiro_crew_answers_a_404_to_every_path_but_its_health(home, root):
    data = app_data(home)
    record(home, ("created", "app"), ("created", "sample_record"), ("created", "consent"))
    before = home["state"].read_text()
    sign_in_gateway(home)
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "refused this shell as the dashboard owner" in r.stdout
    assert home["state"].read_text() == before and (data / "runs.json").exists()
    assert changes(home) == []


def test_cleanup_keeps_the_apps_data_and_record_when_kiro_crew_does_not_answer_after_the_uninstall(home, root):
    data = app_data(home)
    record(home, ("created", "app"), ("created", "sample_record"), ("created", "consent"))
    crew(home, apps={"name": "rb1-team"}, fail_get={"/api/apps/rb1-team": [2]},  # the check after the uninstall
         **{"POST /api/apps/rb1-team/sessions/cleanup": {"ok": True, "failed": 0, "kept_runs": []}})
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not say whether the app rb1-team is installed: its data" in r.stdout
    assert [c[1] for c in changes(home)][-1] == "/api/apps/rb1-team/uninstall"  # the uninstall went out
    assert json.loads(home["state"].read_text())["created"] == ["app", "sample_record", "consent"]
    assert (data / "runs.json").exists()


@pytest.mark.parametrize("answer", [{"error": "502 Bad Gateway"}, "<html>502 Bad Gateway</html>"])
def test_cleanup_keeps_the_app_when_its_sessions_cleanup_answers_an_error(home, root, answer):
    data = app_data(home)
    record(home, ("created", "app"), ("created", "sample_record"))
    crew(home, apps={"name": "rb1-team"}, **{"POST /api/apps/rb1-team/sessions/cleanup": answer})
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "the app's sessions were not all removed" in r.stdout and "run setup.sh to update it" not in r.stdout
    assert [c[1] for c in changes(home)] == ["/api/apps/rb1-team/sessions/cleanup"]  # no disable, no uninstall
    assert json.loads(home["state"].read_text())["created"] == ["app", "sample_record"]
    assert (data / "runs.json").exists()


@pytest.mark.parametrize("runs", ["going", "unlisted"])
def test_cleanup_removes_nothing_while_a_run_is_still_going_or_the_app_does_not_list_its_runs(home, root, runs):
    data = app_data(home)
    knowledge = home["home"] / "workplace" / "rb1" / "knowledge"
    assert run_py(SCRIPTS / "knowledge.py", "install", SAMPLE / "knowledge", knowledge, env=home["env"]).returncode == 0
    record(home, ("created", "app"), ("created", "sample_record"), ("created", "consent"),
           ("members", "robot-quality"))
    before = home["state"].read_text()
    listed = {"runs": [{"id": "r2", "status": "reviewing"}, {"id": "r1", "status": "done"}]}  # r1 signed off
    crew(home, apps={"name": "rb1-team"},
         agents=[{"name": "robot-quality", "kiro_agent": "robot-quality", "workspace": "rb1"}],
         **({"/api/apps/rb1-team/runs": listed} if runs == "going" else {"fail": ["/api/apps/rb1-team/runs"]}),
         **{"POST /api/apps/rb1-team/sessions/cleanup": {"ok": True, "failed": 0, "kept_runs": []}})
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    said = ("run r2 is still going: stop it on the board, then run cleanup.sh again" if runs == "going"
            else "the app rb1-team did not list its runs")
    assert said in r.stdout and "Nothing removed" in r.stdout
    assert changes(home) == []  # no sessions cleanup, no uninstall, no member removed
    assert home["state"].read_text() == before and (data / "runs.json").exists() and knowledge.is_dir()


@pytest.mark.parametrize("runs", ["going", "unlisted"])
def test_cleanup_removes_nothing_while_a_run_of_an_app_installed_before_setup_is_going(home, root, runs):
    data = app_data(home)
    knowledge = home["home"] / "workplace" / "rb1" / "knowledge"
    assert run_py(SCRIPTS / "knowledge.py", "install", SAMPLE / "knowledge", knowledge, env=home["env"]).returncode == 0
    agents = home["home"] / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "robot-quality-agent.json").write_text("{}\n", encoding="utf-8")  # the template its roles run
    record(home, ("found", "app"), ("created", "trust"), ("created", "consent"),
           ("templates", "robot-quality-agent"))
    before, copy = home["state"].read_text(), sorted(p for p in knowledge.rglob("*") if p.is_file())
    crew(home, apps={"name": "rb1-team"}, trusted=["rb1-team"],
         **({"/api/apps/rb1-team/runs": {"runs": [{"id": "r2", "status": "reviewing"}]}} if runs == "going"
            else {"fail": ["/api/apps/rb1-team/runs"]}))
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    assert ("run r2 is still going" if runs == "going" else "did not list its runs") in r.stdout
    assert "Nothing removed" in r.stdout and changes(home) == []  # not even the trust entry
    assert home["state"].read_text() == before and (data / "runs.json").exists()
    assert (agents / "robot-quality-agent.json").exists() and copy
    assert sorted(p for p in knowledge.rglob("*") if p.is_file()) == copy  # the knowledge copy its roles read


@pytest.mark.parametrize("record_app", ["created", "found"])
def test_cleanup_removes_nothing_while_kiro_crew_does_not_say_whether_the_app_is_installed(home, root, record_app):
    data = app_data(home)
    knowledge = home["home"] / "workplace" / "rb1" / "knowledge"
    assert run_py(SCRIPTS / "knowledge.py", "install", SAMPLE / "knowledge", knowledge, env=home["env"]).returncode == 0
    agents = home["home"] / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "robot-quality-agent.json").write_text("{}\n", encoding="utf-8")  # the template its roles run
    record(home, (record_app, "app"), ("created", "trust"), ("created", "consent"),
           ("templates", "robot-quality-agent"))
    before, copy = home["state"].read_text(), sorted(p for p in knowledge.rglob("*") if p.is_file())
    # Kiro Crew answers an error for the app, so cleanup cannot see that run r2 is still going
    crew(home, apps={"name": "rb1-team"}, trusted=["rb1-team"], fail=["/api/apps/rb1-team"],
         **{"/api/apps/rb1-team/runs": {"runs": [{"id": "r2", "status": "reviewing"}]}})
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Kiro Crew did not say whether the app rb1-team is installed: nothing removed" in r.stdout
    assert "Nothing removed: the app, its sessions, its data and the record" in r.stdout
    assert "Done." not in r.stdout and "✓" not in r.stdout  # nothing is reported as removed either
    assert changes(home) == []  # no sessions cleanup, no uninstall, not even the trust entry
    assert home["state"].read_text() == before and (data / "runs.json").exists()
    assert (agents / "robot-quality-agent.json").exists() and copy
    assert sorted(p for p in knowledge.rglob("*") if p.is_file()) == copy  # the templates and copy r2's roles use


def test_cleanup_keeps_a_file_it_cannot_read_or_remove_and_says_what_is_left(home, root):
    knowledge = home["home"] / "workplace" / "rb1" / "knowledge"
    assert run_py(SCRIPTS / "knowledge.py", "install", SAMPLE / "knowledge", knowledge, env=home["env"]).returncode == 0
    copied = json.loads(home["state"].read_text())["knowledge_files"]
    rel = sorted(copied)[0]
    agents = home["home"] / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "robot-quality-agent.json").write_text("{}\n", encoding="utf-8")
    record(home, ("templates", "robot-quality-agent"))
    crew(home)
    (knowledge / rel).chmod(0o000)  # e.g. alice made it unreadable
    agents.chmod(0o555)  # and the templates' folder read-only
    try:
        r = sh(home, root, "cleanup.sh")
    finally:
        (knowledge / rel).chmod(0o644)
        agents.chmod(0o755)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stdout + r.stderr
    assert f"! kept {knowledge / rel}: could not remove it (Permission denied)" in r.stdout
    assert "! kept robot-quality-agent: could not remove it (Permission denied)" in r.stdout
    assert "Not everything was removed" in r.stdout and "Not removed:" in r.stdout  # the summary and the bench note
    state = json.loads(home["state"].read_text())
    assert state["knowledge_files"] == {rel: copied[rel]} and state["templates"] == ["robot-quality-agent"]
    assert {"team_home", "knowledge_dir"} <= set(state["created"])
    assert sorted(p.relative_to(knowledge).as_posix() for p in knowledge.rglob("*") if p.is_file()) == [rel]

    again = sh(home, root, "cleanup.sh")  # fixed: the next cleanup removes what is left
    assert again.returncode == 0, again.stdout + again.stderr
    assert not home["state"].exists() and not knowledge.parent.exists()
    assert not (agents / "robot-quality-agent.json").exists()


def test_cleanup_removes_the_app_and_its_sessions_once_every_run_has_ended(home, root):
    data = app_data(home)
    record(home, ("created", "app"), ("created", "sample_record"), ("created", "consent"))
    crew(home, apps={"name": "rb1-team"},
         **{"/api/apps/rb1-team/runs": {"runs": [{"id": "r3", "status": "stopped"}, {"id": "r2", "status": "failed"},
                                                     {"id": "r1", "status": "done"}]},  # r1 signed off: removed too
            "POST /api/apps/rb1-team/sessions/cleanup": {"ok": True, "failed": 0, "kept_runs": []}})
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    log = calls(home)
    asked = log.index(["GET", "/api/apps/rb1-team/runs"])
    assert asked < log.index(["POST", "/api/apps/rb1-team/sessions/cleanup", '{"all": true}'])  # asked first
    assert [c[1] for c in changes(home)] == ["/api/apps/rb1-team/sessions/cleanup", "/api/apps/rb1-team/disable",
                                             "/api/apps/rb1-team/uninstall"]
    assert "app removed" in r.stdout and not data.parent.exists() and not home["state"].exists()


@pytest.mark.parametrize("route", ["uninstall", "delete"])
def test_cleanup_uninstalls_the_app_through_the_route_this_kiro_crew_has(home, root, route):
    """Kiro Crew 0.12.2 answers the DELETE of an installed app with a 405 (seen on a run on Ubuntu 24.04), so
    cleanup.sh asks for the app's own uninstall route first and falls back to the DELETE where that route answers
    a 405."""
    data = app_data(home)
    record(home, ("created", "app"), ("created", "sample_record"), ("created", "consent"))
    a_405 = "DELETE /api/apps/rb1-team" if route == "uninstall" else "POST /api/apps/rb1-team/uninstall"
    crew(home, apps={"name": "rb1-team"}, code={a_405: 405},
         **{"POST /api/apps/rb1-team/sessions/cleanup": {"ok": True, "failed": 0, "kept_runs": []}})
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "app removed" in r.stdout and not data.parent.exists() and not home["state"].exists()
    sent = [c[:2] for c in changes(home)]
    assert ["POST", "/api/apps/rb1-team/uninstall"] in sent  # asked for, whichever route answers
    assert (["DELETE", "/api/apps/rb1-team"] in sent) == (route == "delete")  # only once the POST answered a 405


LIB_PORT_PROBE = """#!/usr/bin/env bash
set -euo pipefail
ROOT="$1"
. "$ROOT/scripts/lib.sh"
{ printf 'lib=%s\\n' "$KC_PORT"
  bash -c 'printf "child=%s\\n" "${KC_PORT:-unset}"'   # kcapi.sh runs in a child process: exported, or it disagrees
} > "$2"
unset RB1_KCAPI   # the health check then goes through the stand-in curl, which logs the URL it was asked for
crew_up || true
"""


@pytest.mark.parametrize("port", [None, "6000"])
def test_the_gateway_port_is_exported_so_the_health_check_and_the_api_calls_agree(home, root, port):
    """KC_PORT read separately in three places and exported in none of them left the health check on one port and
    kcapi.sh's calls on another. scripts/lib.sh exports it, so every reader sees the same one."""
    curl_log = home["tmp"] / "curl.log"
    curl = home["tmp"] / "bin" / "curl"
    curl.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >> {curl_log}\nexit 1\n', encoding="utf-8")
    curl.chmod(0o755)
    probe = home["tmp"] / "port-probe.sh"
    probe.write_text(LIB_PORT_PROBE, encoding="utf-8")
    seen = home["tmp"] / "port.txt"
    env = {**home["env"], **({"KC_PORT": port} if port else {})}
    r = subprocess.run(["bash", str(probe), str(root), str(seen)], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    want = port or "5476"
    assert seen.read_text().split() == [f"lib={want}", f"child={want}"]
    assert f"http://127.0.0.1:{want}/api/health" in curl_log.read_text().split()


@pytest.mark.parametrize("where", ["jar", "port"])
def test_cleanup_removes_the_cookie_jar_kcapi_keeps_wherever_it_keeps_it(home, root, where):
    """kcapi.sh keeps the owner's session cookie at $KC_JAR, which defaults to the port's name under TMPDIR. cleanup.sh
    removed the default-port path only, so a non-default port or KC_JAR left the cookie behind."""
    tmp = home["tmp"] / "jars"
    tmp.mkdir()
    extra = {"TMPDIR": str(tmp), "KC_PORT": "6000"}
    mine = tmp / "kc-cookies-6000.jar"
    if where == "jar":
        mine = home["tmp"] / "own-cookies.jar"
        extra["KC_JAR"] = str(mine)
    mine.write_text("cookie\n", encoding="utf-8")
    other = tmp / "kc-cookies-5476.jar"  # another port's: not this run's to remove
    other.write_text("cookie\n", encoding="utf-8")
    app_data(home)
    record(home, ("created", "app"), ("created", "sample_record"), ("created", "consent"))
    crew(home, apps={"name": "rb1-team"},
         **{"POST /api/apps/rb1-team/sessions/cleanup": {"ok": True, "failed": 0, "kept_runs": []}})
    r = subprocess.run(["bash", str(root / "cleanup.sh")], input="remove\n", capture_output=True, text=True,
                       env={**home["env"], **extra})
    assert r.returncode == 0, r.stdout + r.stderr
    assert not mine.exists() and other.exists()


def test_cleanup_removes_the_knowledge_source_and_the_workspace_that_are_still_setups(home, root):
    team = home["home"] / "workplace" / "rb1"
    record(home, ("created", "knowledge"), ("knowledge_id", "k1"), ("created", "workspace"))
    crew(home, sources=[{"id": "k1", "name": "rb1", "uri": "/Users/alice/elsewhere"}, {"id": "k2", "name": "x"}],
         workspaces=[{"name": "rb1", "path": str(team)}, {"name": "alice", "path": "/Users/alice"}])
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "knowledge source rb1 removed" in r.stdout and "workspace rb1 removed" in r.stdout
    assert [c[1] for c in changes(home)] == ["/api/knowledge/sources/k1", "/api/workspaces/rb1"]  # by its id
    assert not home["state"].exists()

    # recorded with no id (the reply to its POST had none): the source of that name on the copy, not another
    record(home, ("created", "knowledge"))
    crew(home, sources=[{"id": "k7", "name": "rb1", "uri": "/Users/alice/elsewhere"},
                        {"id": "k8", "name": "rb1", "uri": str(team / "knowledge")}])
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c[1] for c in changes(home)][-1:] == ["/api/knowledge/sources/k8"]
    assert [s["id"] for s in json.loads(home["kc"].read_text())["/api/knowledge/sources"]["sources"]] == ["k7"]


@pytest.mark.parametrize("listed", [{"apps": ["rb1-team", "other-app"]},
                                    {"apps": ["other-app"], "ineffective": ["rb1-team"]}])
def test_cleanup_leaves_an_app_installed_before_setup_and_removes_the_trust_setup_added(home, root, listed):
    data = app_data(home)
    record(home, ("found", "app"), ("created", "trust"), ("created", "consent"), ("created", "ui_dist"))
    (root / "app" / "ui" / "dist").mkdir()
    crew(home, apps={"name": "rb1-team"}, **{"/api/security/trusted-apps": listed})  # stored, in effect or not
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "trust removed" in r.stdout and "kept app/ui/dist: the app rb1-team stays installed" in r.stdout
    assert [c[1] for c in changes(home)] == ["/api/security/trusted-apps/rb1-team"]  # not the app
    after = json.loads(home["kc"].read_text())["/api/security/trusted-apps"]
    assert "rb1-team" not in after["apps"] + after.get("ineffective", [])
    assert (root / "app" / "ui" / "dist").is_dir() and (data / "runs.json").exists() and not home["state"].exists()


def test_cleanup_of_an_earlier_setups_copy_removes_the_scenarios_paths_whatever_they_hold(home):
    env, src = home["env"], knowledge_tree(home["tmp"] / "knowledge")
    dst = home["home"] / "workplace" / "rb1" / "knowledge"
    (dst / "facts").mkdir(parents=True)
    (dst / "a.md").write_text("an older a.md\n", encoding="utf-8")  # an earlier setup's copy, with no file record
    (dst / "facts" / "b.yaml").write_text("b: 1\n", encoding="utf-8")
    (dst / "alice.md").write_text("mine\n", encoding="utf-8")
    record(home, ("created", "team_home"))
    out = run_py(SCRIPTS / "knowledge.py", "remove", src, dst, env=env).stdout
    assert "- 2 files of the knowledge copy" in out and f"! kept {dst}: it holds files setup did not copy there" in out
    assert sorted(p.relative_to(dst).as_posix() for p in dst.rglob("*")) == ["alice.md"]


def test_the_knowledge_copy_neither_writes_nor_deletes_through_a_symbolic_link(home):
    env, src = home["env"], knowledge_tree(home["tmp"] / "knowledge")
    dst = home["home"] / "workplace" / "rb1" / "knowledge"
    k = lambda *a: run_py(SCRIPTS / "knowledge.py", *a, src, dst, env=env)  # noqa: E731
    assert k("install").returncode == 0
    mine = home["home"] / "my docs"  # alice's own folder, with the same bytes as setup's copies
    mine.mkdir()
    (mine / "b.yaml").write_text("b: 1\n", encoding="utf-8")
    (mine / "a.md").write_text("a\n", encoding="utf-8")
    shutil.rmtree(dst / "facts")
    (dst / "facts").symlink_to(mine)  # a copied subfolder replaced by a link: b.yaml has a symlinked parent
    (dst / "a.md").unlink()
    (dst / "a.md").symlink_to(mine / "a.md")  # a copied file replaced by a link
    outside = home["home"] / "workplace" / "rb1" / "alice.md"
    outside.write_text("mine\n", encoding="utf-8")
    state = json.loads(home["state"].read_text())
    state["knowledge_files"]["../alice.md"] = hashlib.sha256(b"mine\n").hexdigest()  # a path out of the copy
    home["state"].write_text(json.dumps(state), encoding="utf-8")

    (src / "facts" / "b.yaml").write_text("b: 2\n", encoding="utf-8")  # the scenario's update: not written there
    r = k("install")
    assert r.returncode == 0, r.stderr
    assert f"! kept {dst / 'facts/b.yaml'}: a symbolic link, under one, or outside the copy" in r.stdout
    assert (mine / "b.yaml").read_text() == "b: 1\n" and (dst / "a.md").is_symlink()

    state = json.loads(home["state"].read_text())
    state.setdefault("knowledge_files", {}).update({"facts/b.yaml": hashlib.sha256(b"b: 1\n").hexdigest(),
                                                   "a.md": hashlib.sha256(b"a\n").hexdigest(),
                                                   "../alice.md": hashlib.sha256(b"mine\n").hexdigest()})
    home["state"].write_text(json.dumps(state), encoding="utf-8")  # as if recorded: remove must not follow them
    r = k("remove")
    assert r.returncode == 0, r.stderr
    for rel in ("a.md", "facts/b.yaml", "../alice.md"):
        assert f"! kept {dst / rel}: a symbolic link, under one, or outside the copy" in r.stdout, rel
    assert (mine / "b.yaml").read_text() == "b: 1\n" and (mine / "a.md").read_text() == "a\n"
    assert (dst / "a.md").is_symlink() and (dst / "facts").is_symlink() and outside.read_text() == "mine\n"


def test_the_knowledge_copy_is_not_followed_when_its_own_folder_is_a_symbolic_link(home):
    env, src = home["env"], knowledge_tree(home["tmp"] / "knowledge")
    dst = home["home"] / "workplace" / "rb1" / "knowledge"
    k = lambda *a: run_py(SCRIPTS / "knowledge.py", *a, src, dst, env=env)  # noqa: E731
    assert k("install").returncode == 0
    mine = home["home"] / "my docs"  # alice moved the copy into her own folder and left a link behind
    shutil.move(str(dst), str(mine))
    dst.symlink_to(mine)
    (mine / "notes.md").write_text("alice\n", encoding="utf-8")
    before = sorted(p.relative_to(mine).as_posix() for p in mine.rglob("*") if p.is_file())
    recorded = home["state"].read_text()

    (src / "facts" / "b.yaml").write_text("b: 2\n", encoding="utf-8")  # the scenario's update: not written there
    r = k("install")
    assert r.returncode == 1 and f"{dst} is a symbolic link (not followed)" in r.stderr
    assert (mine / "facts" / "b.yaml").read_text() == "b: 1\n"

    r = k("remove")
    assert r.returncode == 1, r.stderr
    assert f"! kept {dst}: a symbolic link (not followed)" in r.stdout
    assert sorted(p.relative_to(mine).as_posix() for p in mine.rglob("*") if p.is_file()) == before
    assert dst.is_symlink() and home["state"].read_text() == recorded  # the record stays for the next cleanup


def setup_crew(rig, **kw):
    """Kiro Crew for a setup.sh that runs to the end: the knowledge source is there and indexed"""
    crew(rig, sources=[{"name": "rb1", "sync_status": "synced", "spend": {"files_done": 3, "files_total": 3}}], **kw)


@pytest.mark.skipif(platform.system() not in ("Darwin", "Linux"), reason="setup.sh runs on macOS and Linux")
def test_setup_records_what_it_creates_and_finds_an_app_trust_and_build_that_were_there(home, root):
    setup_crew(home)  # nothing there yet
    r = sh(home, root, "setup.sh", "--consent-session-approval", answer="")
    assert r.returncode == 0, r.stdout + r.stderr
    state = json.loads(home["state"].read_text())
    assert {"app", "trust", "ui_node_modules", "ui_dist", "consent", "sample_record"} <= set(state["created"])
    assert "found" not in state
    sample = home["home"] / ".kiro" / "crew" / "apps" / "rb1-team" / "data" / "sample.json"
    assert json.loads(sample.read_text()) == {"sample": str(root.resolve())}

    home["state"].unlink()
    shutil.rmtree(home["home"])
    home["home"].mkdir()
    for d in ("node_modules", "dist"):
        (root / "app" / "ui" / d).mkdir()
    setup_crew(home, apps={"name": "rb1-team"},  # installed and trusted (stored, not in effect) before setup
               **{"/api/security/trusted-apps": {"apps": [], "ineffective": ["rb1-team"]}})
    r = sh(home, root, "setup.sh", answer="n\n")
    assert r.returncode == 0, r.stdout + r.stderr
    state = json.loads(home["state"].read_text())
    assert state["found"] == ["app"] and state["created"] == ["sample_record", "team_home", "knowledge_dir"]


@pytest.mark.skipif(platform.system() not in ("Darwin", "Linux"), reason="setup.sh runs on macOS and Linux")
@pytest.mark.parametrize("failing", ["/api/apps/rb1-team", "/api/security/trusted-apps"])
def test_setup_stops_before_it_records_anything_when_kiro_crew_does_not_say_what_is_there(home, root, failing):
    setup_crew(home, apps={"name": "rb1-team"}, fail=[failing])
    r = sh(home, root, "setup.sh", "--consent-session-approval", answer="")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Kiro Crew did not" in r.stdout and "run setup.sh again" in r.stdout
    assert not home["state"].exists() and not (home["home"] / ".kiro").exists() and changes(home) == []


@pytest.mark.skipif(platform.system() not in ("Darwin", "Linux"), reason="setup.sh runs on macOS and Linux")
def test_setup_stops_while_kiro_crew_answers_a_404_to_every_path_but_its_health(home, root):
    sign_in_gateway(home)
    r = sh(home, root, "setup.sh", "--consent-session-approval", answer="")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "refused this shell as the dashboard owner" in r.stdout
    assert not home["state"].exists() and not (home["home"] / ".kiro").exists() and changes(home) == []


def linux_env(rig):
    """The rig's environment as on a Linux host: a uname that says Linux, the stand-ins on a relative PATH entry (run
    in rig["tmp"]), no other kirocrew on PATH and none named by RB1_KIROCREW_BIN, KC_KIROCREW or KC_PY"""
    linux = rig["tmp"] / "linux"
    linux.mkdir(exist_ok=True)
    (linux / "uname").write_text(UNAME, encoding="utf-8")
    (linux / "uname").chmod(0o755)
    rest = [d for d in os.environ["PATH"].split(os.pathsep) if d and not os.path.exists(os.path.join(d, "kirocrew"))]
    env = {k: v for k, v in rig["env"].items() if k not in ("RB1_KIROCREW_BIN", "KC_KIROCREW", "KC_PY")}
    return {**env, "PATH": os.pathsep.join([str(linux), "bin", *rest])}


def on_linux(rig, script, *args, answer=""):
    return subprocess.run(["bash", str(script), *args], input=answer, capture_output=True, text=True,
                          env=linux_env(rig), cwd=rig["tmp"])


def the_kirocrew(rig):
    return str((rig["tmp"] / "bin" / "kirocrew").resolve())  # by its absolute path, though PATH has it as bin/


def test_setup_dry_run_on_a_linux_host_goes_to_the_end(home):
    crew(home)
    r = on_linux(home, SAMPLE / "setup.sh", "--dry-run")
    assert r.returncode == 0, r.stdout + r.stderr
    release = Path("/etc/os-release")
    pretty = next((ln.split("=", 1)[1].strip().strip('"') for ln in release.read_text().splitlines()
                   if ln.startswith("PRETTY_NAME=")), "Linux") if release.exists() else "Linux"
    assert f"✓\x1b[0m {pretty} ({platform.machine()})" in r.stdout and "macOS" not in r.stdout
    assert f"kirocrew {the_kirocrew(home)}" in r.stdout and "Dry run: nothing was changed." in r.stdout
    assert {c[0] for c in calls(home)} == {"GET"} and not home["state"].exists()


def test_setup_on_a_linux_host_names_the_kirocrew_on_path_in_the_templates_by_its_absolute_path(home, root):
    setup_crew(home)
    r = on_linux(home, root / "setup.sh", "--consent-session-approval")
    assert r.returncode == 0, r.stdout + r.stderr
    for name in MEMBERS:
        t = json.loads((home["home"] / ".kiro" / "agents" / f"{name}-agent.json").read_text(encoding="utf-8"))
        assert t["mcpServers"]["kirocrew-core"]["command"] == the_kirocrew(home)
    assert "loads the team's agent templates: kirocrew restart (or quit the desktop app" in r.stdout


def test_setup_on_a_linux_host_with_no_kirocrew_program_stops_before_it_records_anything(home, root):
    setup_crew(home)
    (home["tmp"] / "bin" / "kirocrew").unlink()
    r = on_linux(home, root / "setup.sh", "--consent-session-approval")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "cannot find the kirocrew program" in r.stderr and "set RB1_KIROCREW_BIN" in r.stderr
    assert not home["state"].exists() and not (home["home"] / ".kiro").exists() and calls(home) == []


def test_cleanup_on_a_linux_host_says_how_to_start_kiro_crew(home, root):
    record(home, ("created", "app"))
    crew(home, up=[])
    r = on_linux(home, root / "cleanup.sh", answer="remove\n")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Kiro Crew is not running: start it (the desktop app, kirocrew gateway, or kirocrew service" in r.stdout


class Gateway(BaseHTTPRequestHandler):
    """A gateway on loopback that takes the made-up link token for a session cookie, as Kiro Crew's does"""

    def do_GET(self):  # noqa: N802
        url = urlsplit(self.path)
        if url.path == "/" and parse_qs(url.query).get("token") == ["alice-link-token"]:
            self.send_response(200)
            self.send_header("Set-Cookie", "s=alice-session; Path=/; HttpOnly")
            body = b""
        elif url.path in ("/api/auth/me", "/api/version") and "s=alice-session" in (self.headers["Cookie"] or ""):
            self.send_response(200)
            body = b'{"version": "0.13.0-test"}'
        else:
            self.send_response(401)
            body = b""
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_kcapi_on_a_linux_host_mints_its_token_with_the_kirocrew_program(home):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port, log, jar = server.server_address[1], home["tmp"] / "kirocrew.log", home["tmp"] / "jar"
    env = {**linux_env(home), "KC_PORT": str(port), "KC_JAR": str(jar), "FAKE_KIROCREW_LOG": str(log)}
    kc = ["bash", str(SAMPLE / "app" / "scripts" / "kcapi.sh"), "GET", "/api/version"]
    try:
        r = subprocess.run(kc, capture_output=True, text=True, env=env, cwd=home["tmp"])
        assert r.returncode == 0 and json.loads(r.stdout) == {"version": "0.13.0-test"}, r.stdout + r.stderr
        assert log.read_text().splitlines() == [f"bin/kirocrew token --port {port}"]  # the one on PATH
        alices = home["tmp"] / "alices-kirocrew"
        alices.write_text(KIROCREW, encoding="utf-8")
        alices.chmod(0o755)
        jar.unlink()
        r = subprocess.run(kc, capture_output=True, text=True, env={**env, "KC_KIROCREW": str(alices)},
                           cwd=home["tmp"])
        assert r.returncode == 0 and json.loads(r.stdout) == {"version": "0.13.0-test"}, r.stdout + r.stderr
        assert log.read_text().splitlines()[1:] == [f"{alices} token --port {port}"]  # KC_KIROCREW's, when set
    finally:
        server.shutdown()
        server.server_close()


def test_nothing_setup_creates_shares_a_name_or_a_path_with_the_in_vehicle_app(tmp_path):
    """D1: both apps install into one Kiro Crew side by side, so cleanup.sh of one never removes the other's. Skips
    when the in-vehicle scenario is not in the checkout."""
    iv = SAMPLE.parent / "in-vehicle-dev-server"
    if not (iv / "scripts" / "lib.sh").is_file():
        pytest.skip("the in-vehicle scenario is not in this checkout")
    names = ("APP", "APP_LABEL", "APP_DATA", "RUNS", "TEAM_HOME", "WORKSPACE", "KNOWLEDGE", "BACKUP")

    def read(root):
        script = f'ROOT={root}; source {root}/scripts/lib.sh; ' + "; ".join(
            [f'echo "{n}=${n}"' for n in names] + ['echo "TEMPLATES=${TEMPLATES[*]}"'])
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                             env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]}, check=True).stdout
        return dict(ln.split("=", 1) for ln in out.splitlines())
    mine, theirs = read(SAMPLE), read(iv)
    for n in names:
        assert mine[n] != theirs[n], n
        assert not mine[n].startswith(theirs[n] + "/") and not theirs[n].startswith(mine[n] + "/"), n
    assert set(mine["TEMPLATES"].split()).isdisjoint(theirs["TEMPLATES"].split())
    assert mine["APP"] == "rb1-team" and mine["KNOWLEDGE"] == "rb1"


def frozen_backup(rig, root, before, written):
    """The app's backup of checks/frozen.json (app/backend/team/freeze.py): what it was before the app's first freeze
    (*before*: its text, or None) and the record the app wrote last (*written*), which is in the checkout now."""
    rec = root / "checks" / "frozen.json"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(written, encoding="utf-8")
    data = rig["home"] / ".kiro" / "crew" / "apps" / "rb1-team" / "data"
    data.mkdir(parents=True, exist_ok=True)
    backup = data / "frozen-original.json"
    backup.write_text(json.dumps({"record": str(rec), "text": before,
                                  "written": hashlib.sha256(written.encode()).hexdigest()}), encoding="utf-8")
    return rec, backup


@pytest.mark.parametrize("before", [None, '{"status": "frozen", "approved": {"by": "bob", "at": "2026-12-01"}}\n'])
def test_frozen_py_puts_the_record_back_while_it_is_still_the_apps_last_one(home, root, before):
    rec, backup = frozen_backup(home, root, before, '{"status": "frozen", "approved": {"by": "alice"}}\n')
    plan = run_py(SCRIPTS / "frozen.py", "plan", backup)
    assert plan.returncode == 0 and ("removed" if before is None else "put back") in plan.stdout
    assert rec.exists() and backup.exists()  # plan changes nothing
    r = run_py(SCRIPTS / "frozen.py", "restore", backup)
    assert r.returncode == 0, r.stdout
    assert (not rec.exists()) if before is None else rec.read_text(encoding="utf-8") == before
    assert not backup.exists()


def test_frozen_py_keeps_a_record_someone_changed_after_the_app(home, root):
    rec, backup = frozen_backup(home, root, None, '{"by": "alice"}\n')
    rec.write_text('{"by": "bob, by hand"}\n', encoding="utf-8")
    r = run_py(SCRIPTS / "frozen.py", "restore", backup)
    assert r.returncode == 0 and "kept, someone changed it" in r.stdout
    assert rec.read_text(encoding="utf-8") == '{"by": "bob, by hand"}\n' and not backup.exists()


def test_cleanup_puts_the_freeze_record_back_before_it_removes_the_apps_data(home, root):
    before = '{"status": "frozen", "approved": {"by": "bob", "at": "2026-12-01"}}\n'
    rec, backup = frozen_backup(home, root, before, '{"by": "alice"}\n')
    record(home, ("created", "app"), ("created", "sample_record"))
    crew(home, apps={"name": "rb1-team"},
         **{"POST /api/apps/rb1-team/sessions/cleanup": {"ok": True, "failed": 0, "kept_runs": []}})
    dry = sh(home, root, "cleanup.sh", "--dry-run")
    assert "checks/frozen.json: put back as it was before the app's first freeze" in dry.stdout
    assert rec.read_text(encoding="utf-8") == '{"by": "alice"}\n'
    r = sh(home, root, "cleanup.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    assert rec.read_text(encoding="utf-8") == before and not backup.parent.parent.exists()
