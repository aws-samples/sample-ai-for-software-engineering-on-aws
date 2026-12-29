#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""bench/cc1.sh's owner commands (start, stop, reset, stop-vstatd) and the physical actions, with a stand-in docker
and a bench state directory of the test's own. No QEMU, no Docker: the PATH the script gets has the stand-in and
/usr/bin and /bin only, and setUp checks that `docker` is the stand-in before anything runs.

    python3 bench/tests/test_cc1_lock.py
"""
import importlib
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
BENCH = HERE.parent
sys.path.insert(0, str(BENCH / "lib"))
CC1, GATE = BENCH / "cc1.sh", BENCH / "lib" / "gate.py"

# The stand-in docker: records each call, keeps "the container" as a file, answers the few things cc1.sh asks the
# target over ssh, and pauses at a step named in FAKE_PAUSE until the test writes go-<step>.
FAKE_DOCKER = r'''#!PYTHON
import json, os, pathlib, signal, sys, time
signal.signal(signal.SIGINT, signal.SIG_DFL)  # as the docker CLI: a Ctrl-C ends it, with no Python traceback
root = pathlib.Path(os.environ["FAKE_ROOT"])
args = sys.argv[1:]
with open(root / "docker.log", "a") as f:
    f.write(json.dumps(args) + "\n")
def pause(step):
    if step in os.environ.get("FAKE_PAUSE", "").split(","):
        (root / f"at-{step}").touch()
        end = time.time() + 30
        while not (root / f"go-{step}").exists() and time.time() < end:
            time.sleep(0.02)
digest = os.environ["FAKE_DIGEST"]
cmd = args[0]
if cmd == "inspect":
    print("true" if (root / "running").exists() else "false")
elif cmd == "rm":
    pause("rm")
    if os.environ.get("FAKE_RM_CANCELLED"):  # the CLI ended before the daemon removed anything
        sys.exit(130)
    (root / "running").unlink(missing_ok=True)
elif cmd == "ps":
    if os.environ.get("FAKE_PS_FAILS"):
        sys.exit(1)  # no daemon to ask
    if (root / "running").exists():
        print("0123456789ab")
elif cmd == "build":
    pause("build")
elif cmd == "run":
    (root / "running").touch()
    pause("run")  # the new container is there, and cc1.sh has not yet recorded it
    if os.environ.get("FAKE_LINGER"):  # a helper that outlives the CLI, with the CLI's descriptors
        import subprocess
        h = subprocess.Popen(["sleep", "30"], close_fds=False, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (root / "linger.pid").write_text(str(h.pid))
    print("0123456789ab")
elif cmd == "exec":
    rest = [a for a in args[1:] if a != "-i"][1:]
    if not sys.stdin.isatty():
        sys.stdin.read()
    if rest[0] == "cat" and rest[1] == "/state/deployed.json":
        print(json.dumps({"approved_digest": digest}))
    elif rest[0] == "ssh":
        remote = " ".join(rest[rest.index("root@127.0.0.1") + 1:])
        if "run-replay" in remote:
            pause("replay")
            sys.exit(1)  # no RESULT line: cc1.sh says the replay failed
        if "sha256sum /usr/bin/vstatd" in remote:
            pause("readback")
            print(f"{os.environ.get('FAKE_READBACK', digest)}  /usr/bin/vstatd")
'''

D = "c" * 64  # the installed and approved build in the stand-in


def mutating(calls):
    """The docker calls that change the container or the target: rm, run, and any ssh into the target."""
    return [c for c in calls if c[0] in ("rm", "run") or (c[0] == "exec" and "ssh" in c)]


class Cc1Lock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.root, self.state, fakebin = root, root / "state", root / "bin"
        fakebin.mkdir()
        docker = fakebin / "docker"
        docker.write_text(FAKE_DOCKER.replace("PYTHON", sys.executable))
        docker.chmod(0o755)
        (fakebin / "python3").symlink_to(sys.executable)
        (fakebin / "bash").symlink_to(os.environ.get("CC1_TEST_BASH") or shutil.which("bash"))
        path = f"{fakebin}:/usr/bin:/bin"
        self.assertEqual(shutil.which("docker", path=path), str(docker))  # never the real bench's docker
        self.env = {"PATH": path, "HOME": str(root), "CC1_BENCH_STATE": str(self.state), "FAKE_ROOT": str(root),
                    "FAKE_DIGEST": D, "CC1_APPROVAL_TIMEOUT_S": "20", "CC1_LOCK_TIMEOUT_S": "10",
                    "CC1_REQUESTER": "alice (stand-in)"}
        os.environ["CC1_BENCH_STATE"] = str(self.state)
        os.environ["CC1_LOCK_TIMEOUT_S"] = "10"
        os.environ["CC1_REQUESTER"] = "alice (stand-in)"
        import benchstate
        self.bs = importlib.reload(benchstate)
        self.procs = []

    def tearDown(self):
        linger = self.root / "linger.pid"
        if linger.exists():
            try:
                os.kill(int(linger.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                p.wait()
        for step in ("rm", "replay", "run", "build"):
            (self.root / f"go-{step}").touch()
        time.sleep(0.1)
        self.tmp.cleanup()

    # ---- helpers ----
    def cc1(self, *args, extra=None, timeout=40):
        return subprocess.run(["bash", str(CC1), *args], env={**self.env, **(extra or {})}, capture_output=True,
                              text=True, timeout=timeout, stdin=subprocess.DEVNULL)

    def cc1_async(self, *args, extra=None):
        p = subprocess.Popen(["bash", str(CC1), *args], env={**self.env, **(extra or {})}, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def popen(self, argv):
        p = subprocess.Popen(argv, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        return p

    def calls(self):
        import json
        log = self.root / "docker.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def clear_calls(self):
        (self.root / "docker.log").unlink(missing_ok=True)

    def wait_for(self, what, cond, s=15):
        end = time.time() + s
        while time.time() < end:
            v = cond()
            if v:
                return v
            time.sleep(0.05)
        self.fail(f"timed out waiting for {what}")

    def running_container(self):
        (self.root / "running").touch()

    def ready(self):
        """QEMU runs, the target is known, the supply allows physical actions."""
        self.running_container()
        self.bs.set_target("known", "test")
        self.bs.set_supply(13.5, "on", by="alice")

    def approve(self, rid, digest=D):
        self.bs.decide(rid, "approved", "alice", digest_prefix=digest[:6])

    def live_pid(self):
        p = self.popen(["sleep", "60"])
        return p.pid

    def dead_pid(self):
        p = subprocess.Popen(["true"])
        p.wait()
        return p.pid

    def busy_with(self, action, pid=None):
        """An approved action of the gate in progress (as cc1.sh's physical() leaves it), held by a live process."""
        r = self.bs.new_request(action, D)
        self.approve(r["id"])
        self.bs.begin(r["id"], action, D, pid or self.live_pid())
        return r["id"]

    # ---- no action running: as before ----
    def test_without_an_action_the_owner_commands_do_what_they_did(self):
        self.bs.set_supply(13.5, "on", by="alice")
        r = self.cc1("start", "--shift", "3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "started cc1-bench, icount shift=3")
        self.assertEqual([c[0] for c in self.calls()], ["build", "volume", "volume", "rm", "run"])
        self.assertIn("CC1_ICOUNT_SHIFT=3", self.calls()[-1])
        self.assertEqual(self.bs.target()["state"], "known")
        r = self.cc1("reset")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), f"vstatd stopped, /run/vstatd empty, approved build {D} installed")
        r = self.cc1("stop-vstatd")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "vstatd stopped"), r.stderr)
        r = self.cc1("stop")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "stopped"), r.stderr)
        self.assertEqual(self.bs.target()["state"], "off")
        self.assertFalse((self.root / "running").exists())
        events = [e.get("event") for e in self.bs.records()]
        self.assertIn("reset", events)
        self.assertIn("stop-vstatd", events)

    def test_the_lock_is_released_after_an_owner_command(self):
        self.ready()
        self.assertEqual(self.cc1("stop-vstatd").returncode, 0)
        r = self.bs.new_request("deploy", D)
        self.approve(r["id"])
        t0 = time.monotonic()
        self.bs.begin(r["id"], "deploy", D, os.getpid())
        self.assertLess(time.monotonic() - t0, 1)

    def test_owner_commands_run_from_the_bench_directory(self):
        self.ready()
        r = subprocess.run(["bash", "cc1.sh", "stop"], cwd=BENCH, env=self.env, capture_output=True, text=True,
                           timeout=40, stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "stopped"), r.stderr)

    def test_a_helper_docker_leaves_behind_does_not_keep_the_lock(self):
        r = self.cc1("start", extra={"FAKE_LINGER": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.root / "linger.pid").exists())
        r = self.cc1("stop", extra={"CC1_LOCK_TIMEOUT_S": "1"})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "stopped"), r.stderr)

    def test_an_interrupted_start_or_stop_leaves_the_target_unknown_and_refuses_a_waiting_approval(self):
        """From glayyiyi's review of 076f1a6: target.json and its since changed only at fresh-boot / off, so a signal
        between `docker run` and fresh-boot left a pristine container with the old known state and since, and an
        approved restart that waited still passed begin (and would record "restarted with <digest>"). The signal goes
        to the pid the caller has (after the exec, gate.py hold), at either step, SIGTERM and SIGINT."""
        for cmd, step in (("start", "run"), ("start", "rm"), ("stop", "rm")):
            for sig in (signal.SIGTERM, signal.SIGINT):
                with self.subTest(cmd=cmd, step=step, sig=sig.name):
                    self.ready()
                    since = self.bs.target()["since"]
                    r = self.bs.new_request("restart", D)
                    self.approve(r["id"])
                    for f in (f"at-{step}", f"go-{step}"):
                        (self.root / f).unlink(missing_ok=True)
                    owner = self.cc1_async(cmd, extra={"FAKE_PAUSE": step})
                    self.wait_for(f"{cmd} at docker {step}", lambda: (self.root / f"at-{step}").exists())
                    owner.send_signal(sig)
                    time.sleep(0.3)
                    (self.root / f"go-{step}").touch()  # a stand-in docker the signal did not reach goes on
                    out, err = owner.communicate(timeout=15)
                    self.assertNotIn("Traceback", err)
                    self.assertNotEqual(owner.returncode, 0)
                    time.sleep(0.5)
                    t = self.bs.target()
                    self.assertEqual(t["state"], "unknown", t)
                    self.assertNotEqual(t["since"], since)
                    self.assertIn(f"bench/cc1.sh {cmd}", t["why"])
                    b = subprocess.run([sys.executable, str(GATE), "begin", r["id"], "restart", D, "--pid",
                                        str(self.live_pid())], env=self.env, capture_output=True, text=True,
                                       timeout=20)
                    self.assertEqual(b.returncode, 1, b.stdout)
                    self.assertIn("the target is unknown", b.stderr)
                    self.assertNotEqual(self.bs.target()["state"], "busy")

    def test_start_builds_before_it_takes_the_lock(self):
        """From glayyiyi's review of 076f1a6: start held the state lock through `docker build`, which on a cold cache
        can outlast CC1_LOCK_TIMEOUT_S, so an approved action's begin was refused. The build and the volumes come
        first; the begin waits for nothing (and start, now under the lock, is refused as the action runs)."""
        self.ready()
        r = self.bs.new_request("deploy", D)
        self.approve(r["id"])
        owner = self.cc1_async("start", extra={"FAKE_PAUSE": "build"})
        self.wait_for("start at docker build", lambda: (self.root / "at-build").exists())
        t0 = time.monotonic()
        b = subprocess.run([sys.executable, str(GATE), "begin", r["id"], "deploy", D, "--pid", str(self.live_pid())],
                           env={**self.env, "CC1_LOCK_TIMEOUT_S": "1"}, capture_output=True, text=True, timeout=20)
        self.assertEqual(b.returncode, 0, b.stderr)
        self.assertLess(time.monotonic() - t0, 1)
        (self.root / "go-build").touch()
        out, err = owner.communicate(timeout=30)
        self.assertEqual(owner.returncode, 1)
        self.assertIn("deploy of", err)
        self.assertEqual([c[0] for c in self.calls()], ["build", "volume", "volume"])  # no rm, no run
        self.assertEqual(self.bs.target()["state"], "busy")
        self.bs.end(r["id"], True, "test")

    def test_stop_vstatd_refused_during_an_action_names_no_approver_pid_or_request(self):
        """From glayyiyi's review of 076f1a6: stop-vstatd needs no approval, but its refusal named the approver, the
        process and the request. It says what runs and what to do; start, stop and reset keep the long text."""
        self.ready()
        rid = self.busy_with("replay")
        pid = self.bs.target()["pid"]
        r = self.cc1("stop-vstatd")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"replay of {D[:12]} is in progress", r.stderr)
        for word in ("approved by", "requested by", "alice", rid, str(pid), "pid"):
            self.assertNotIn(word, r.stderr, word)
        r = self.cc1("reset")
        self.assertIn(f"approved by alice, bench/cc1.sh pid {pid}", r.stderr)
        self.bs.end(rid, True, "test")

    def signals_child(self):
        """A command for gate.py hold that writes down the SIGINTs and SIGTERMs it gets in its first second after the
        first one. → (argv, the file it writes them to)."""
        out = self.root / "signals.txt"
        code = ("import pathlib, signal, sys, time\n"
                "out = pathlib.Path(sys.argv[1]); got = []\n"
                "for s in (signal.SIGINT, signal.SIGTERM, signal.SIGQUIT):\n"
                "    signal.signal(s, lambda k, _: got.append(signal.Signals(k).name))\n"
                "(out.parent / 'child-ready').touch()\n"
                "end = time.time() + 15\n"
                "while not got and time.time() < end:\n"
                "    time.sleep(0.02)\n"
                "time.sleep(1)\n"
                "out.write_text(' '.join(got))\n")
        return [sys.executable, "-c", code, str(out)], out

    def test_ctrl_c_reaches_the_command_under_hold_once(self):
        """From glayyiyi's review of 076f1a6: on Ctrl-C the terminal sent SIGINT to the process group, the command
        included, and hold forwarded it once more. A terminal of the test's own (a pty) sends the Ctrl-C."""
        import pty
        argv, out = self.signals_child()
        pid, master = pty.fork()
        if pid == 0:  # the child: gate.py hold, the session leader of the pty, as a person's shell would run it
            try:
                os.execve(sys.executable, [sys.executable, str(GATE), "hold", "--", *argv], self.env)
            finally:
                os._exit(127)
        try:
            self.wait_for("the command under hold", lambda: (self.root / "child-ready").exists())
            os.write(master, b"\x03")  # Ctrl-C
            _, status = os.waitpid(pid, 0)
        finally:
            os.close(master)
        self.assertEqual(out.read_text(), "SIGINT")
        self.assertEqual(os.waitstatus_to_exitcode(status), 0)

    def test_a_signal_to_hold_or_its_process_group_reaches_the_command_once(self):
        """The inputs beside the review's: SIGTERM, SIGINT and SIGQUIT (Ctrl-\\) to hold's pid (a caller's terminate()),
        and SIGTERM to hold's process group (as the bench server stops what it started, os.killpg)."""
        for sig, group in ((signal.SIGTERM, False), (signal.SIGINT, False), (signal.SIGTERM, True),
                           (signal.SIGQUIT, False)):
            with self.subTest(sig=sig.name, group=group):
                argv, out = self.signals_child()
                for f in (out, self.root / "child-ready"):
                    f.unlink(missing_ok=True)
                p = subprocess.Popen([sys.executable, str(GATE), "hold", "--", *argv], env=self.env,
                                     start_new_session=True, stdin=subprocess.DEVNULL)
                self.procs.append(p)
                self.wait_for("the command under hold", lambda: (self.root / "child-ready").exists())
                os.killpg(p.pid, sig) if group else p.send_signal(sig)
                self.assertEqual(p.wait(timeout=15), 0)
                self.assertEqual(out.read_text(), sig.name)

    def test_a_signal_before_the_command_starts_still_reaches_it(self):
        """From glayyiyi's review of 076f1a6: hold installed its handlers after Popen, so a signal in between killed
        hold and left the command running with the lock. The stand-in Popen gets one just before it starts it."""
        code = ("import os, signal, subprocess, sys; sys.path.insert(0, sys.argv[1]); import benchstate as bs\n"
                "real = subprocess.Popen\n"
                "def popen(*a, **k):\n"
                "    os.kill(os.getpid(), signal.SIGTERM)\n"
                "    return real(*a, **k)\n"
                "bs.subprocess.Popen = popen\n"
                "print(bs.hold(['sleep', '10']), flush=True)\n")
        t0 = time.monotonic()
        r = subprocess.run([sys.executable, "-c", code, str(BENCH / "lib")], env=self.env, capture_output=True,
                           text=True, timeout=30)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, str(128 + signal.SIGTERM)), r.stderr)
        self.assertLess(time.monotonic() - t0, 5)

    def test_the_owner_commands_run_without_the_scripts_exec_bit(self):
        """From glayyiyi's review of 076f1a6: the re-exec under hold ran cc1.sh as a program, so a cc1.sh without its
        exec bit (or a bash other than the one that ran it) failed. It runs with the bash that ran it."""
        copy = self.root / "bench-copy"
        shutil.copytree(BENCH / "lib", copy / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(CC1, copy / "cc1.sh")
        (copy / "cc1.sh").chmod(0o644)
        self.ready()
        r = subprocess.run(["bash", str(copy / "cc1.sh"), "stop"], env=self.env, capture_output=True, text=True,
                           timeout=40, stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "stopped"), r.stderr)

    def test_an_approval_request_with_no_target_since_is_refused(self):
        """From glayyiyi's review of 076f1a6 (7): a request written before target_since existed is refused at begin
        and its approval is not used."""
        self.ready()
        r = self.bs.new_request("restart", D)
        path = self.state / "requests" / f"{r['id']}.json"
        req = json.loads(path.read_text())
        del req["target_since"]
        path.write_text(json.dumps(req))
        self.approve(r["id"])
        with self.assertRaises(self.bs.GateError) as e:
            self.bs.begin(r["id"], "restart", D, self.live_pid())
        self.assertIn("the target changed while request", str(e.exception))
        self.assertFalse((self.state / "decisions" / f"{r['id']}.used").exists())
        self.assertEqual(self.bs.target()["state"], "known")

    # ---- an approved action in progress: refused, nothing changed ----
    def test_refused_while_an_approved_action_runs(self):
        for action in ("deploy", "restart", "replay"):
            with self.subTest(action=action):
                self.ready()
                rid = self.busy_with(action)
                before = self.bs.target()
                self.clear_calls()
                for cmd in ("start", "stop", "reset", "stop-vstatd"):
                    r = self.cc1(cmd)
                    self.assertEqual(r.returncode, 1, (cmd, r.stdout))
                    if cmd == "stop-vstatd":  # no approval needed: the action only (review of 076f1a6)
                        self.assertIn(f"{action} of {D[:12]} is in progress; try again", r.stderr, cmd)
                        continue
                    self.assertIn(f"{action} of {D[:12]} is in progress (request {rid}", r.stderr, cmd)
                    self.assertIn("requested by alice (stand-in)", r.stderr, cmd)
                    self.assertIn("approved by alice", r.stderr, cmd)
                self.assertEqual(mutating(self.calls()), [])
                self.assertTrue((self.root / "running").exists())
                self.assertEqual(self.bs.target(), before)
                self.bs.end(rid, True, "test")

    def test_a_replay_in_progress_end_to_end_then_killed_leaves_unknown(self):
        self.ready()
        p = self.cc1_async("replay", "--kind", "run", "--out", str(self.root / "run-1"), extra={"FAKE_PAUSE": "replay"})
        req = self.wait_for("the replay request", lambda: self.bs.pending())
        self.approve(req[0]["id"])
        self.wait_for("the replay on the target", lambda: (self.root / "at-replay").exists())
        self.assertEqual(self.bs.target()["state"], "busy")
        self.clear_calls()
        for cmd in ("stop", "start", "reset"):
            r = self.cc1(cmd)
            self.assertEqual(r.returncode, 1, cmd)
            self.assertIn("replay of", r.stderr)
            self.assertIn(f"bench/cc1.sh pid {p.pid}", r.stderr)
        self.assertEqual(mutating(self.calls()), [])
        self.assertTrue((self.root / "running").exists())
        os.kill(p.pid, signal.SIGKILL)  # the replay's cc1.sh dies mid-action: no on_exit
        p.wait()
        t = self.bs.target()
        self.assertEqual(t["state"], "unknown")
        self.assertIn("interrupted", t["why"])
        r = self.cc1("stop")  # as before: only a reconcile at the console from here
        self.assertEqual(r.returncode, 1)
        self.assertIn("Reconcile at the operator console", r.stderr)

    def test_a_restart_or_replay_during_an_action_leaves_the_target_busy(self):
        """A deploy changes the installed build by design: a second command that reads it then is refused as busy,
        and does not write unknown over the action in progress."""
        other = {"FAKE_READBACK": "f" * 64}
        for cmd in (("restart",), ("replay", "--kind", "run", "--out", str(self.root / "run-2"))):
            with self.subTest(cmd=cmd[0]):
                self.ready()
                rid = self.busy_with("deploy")
                before = self.bs.target()
                r = self.cc1(*cmd, extra=other)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("the target is busy: deploy in progress", r.stderr)
                self.assertNotIn("not the approved one", r.stderr)
                self.assertEqual(self.bs.target(), before)
                self.bs.end(rid, True, "test")

    def test_a_deploy_that_ends_while_a_restart_reads_the_build_is_not_written_over(self):
        """Seen on the real bench: restart read the old approval, then the new file, and by the time it wrote, the
        deploy had ended and the target was known again."""
        self.ready()
        rid = self.busy_with("deploy")
        p = self.cc1_async("restart", extra={"FAKE_PAUSE": "readback", "FAKE_READBACK": "f" * 64})
        self.wait_for("the restart at its read of the build", lambda: (self.root / "at-readback").exists())
        self.bs.end(rid, True, "test")
        after = self.bs.target()
        (self.root / "go-readback").touch()
        _, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 1, err)
        self.assertIn("the target changed during the check of the installed build", err)
        self.assertEqual(self.bs.target(), after)

    def test_an_installed_build_that_is_not_the_approved_one_is_unknown(self):
        self.ready()
        r = self.cc1("restart", extra={"FAKE_READBACK": "f" * 64})
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("refused: installed build is not the approved one", r.stderr)
        self.assertEqual(self.bs.target()["state"], "unknown")

    def test_a_stop_that_did_not_remove_the_container_leaves_the_target_unknown(self):
        self.ready()
        r = self.cc1("stop", extra={"FAKE_RM_CANCELLED": "1"})
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("cc1-bench is still there", r.stderr)
        self.assertEqual(self.bs.target()["state"], "unknown")
        self.assertTrue((self.root / "running").exists())

    def test_a_stop_that_cannot_ask_docker_leaves_the_target_unknown(self):
        self.ready()
        r = self.cc1("stop", extra={"FAKE_RM_CANCELLED": "1", "FAKE_PS_FAILS": "1"})
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("docker ps failed", r.stderr)
        self.assertEqual(self.bs.target()["state"], "unknown")

    # ---- the check and the change are one step ----
    def test_no_action_begins_between_the_check_and_the_change_of_stop_or_start(self):
        for cmd, after in (("stop", "the target is off"), ("start", "the target changed while request")):
            with self.subTest(cmd=cmd):
                self.ready()
                r = self.bs.new_request("deploy", D)
                self.approve(r["id"])
                for f in ("at-rm", "go-rm"):
                    (self.root / f).unlink(missing_ok=True)
                owner = self.cc1_async(cmd, extra={"FAKE_PAUSE": "rm"})
                self.wait_for(f"{cmd} at docker rm", lambda: (self.root / "at-rm").exists())
                begin = self.popen([sys.executable, str(GATE), "begin", r["id"], "deploy", D, "--pid",
                                    str(self.live_pid())])
                time.sleep(0.5)
                self.assertIsNone(begin.poll(), f"the action began while {cmd} was between its check and its change")
                (self.root / "go-rm").touch()
                out, err = owner.communicate(timeout=30)
                self.assertEqual(owner.returncode, 0, err)
                out, err = begin.communicate(timeout=30)
                self.assertEqual(begin.returncode, 1)
                self.assertIn(after, err)
                self.assertNotEqual(self.bs.target()["state"], "busy")

    def test_start_while_a_request_waits_refuses_the_action(self):
        self.ready()
        p = self.cc1_async("restart")
        req = self.wait_for("the restart request", lambda: self.bs.pending())
        self.clear_calls()
        r = self.cc1("start")  # the bench owner restarts QEMU while the request waits at the console
        self.assertEqual(r.returncode, 0, r.stderr)
        self.approve(req[0]["id"])
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 1)
        self.assertIn("the target changed while request", err)
        self.assertFalse([c for c in self.calls() if "systemctl restart vstatd && systemctl is-active vstatd" in c])
        t = self.bs.target()
        self.assertEqual(t["state"], "known")
        self.assertIn("pristine image", t["why"])

    def test_stop_while_a_request_waits_is_allowed_and_the_action_refused(self):
        self.ready()
        bin_ = self.root / "vstatd"
        bin_.write_bytes(b"a stand-in build\n")
        p = self.cc1_async("deploy", str(bin_))
        req = self.wait_for("the deploy request", lambda: self.bs.pending())
        self.assertEqual(self.cc1("stop").returncode, 0)
        self.clear_calls()
        self.approve(req[0]["id"], req[0]["digest"])
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 1)
        self.assertIn("the target is off", err)
        self.assertEqual(mutating(self.calls()), [])
        self.assertEqual(self.bs.target()["state"], "off")

    def test_a_change_during_the_actions_own_checks_refuses_it(self):
        self.ready()
        since = self.bs.target()["since"]
        time.sleep(0.01)
        self.bs.set_target("known", "booted from the pristine image; no build installed")
        r = subprocess.run([sys.executable, str(GATE), "authorize", "restart", D, "--since", since], env=self.env,
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 1)
        self.assertIn("changed during the checks", r.stderr)
        self.assertEqual(self.bs.pending(), [])

    # ---- a holder that died, or one that keeps the lock ----
    def hold_lock(self):
        code = ("import fcntl, sys, time; f = open(sys.argv[1], 'a'); fcntl.flock(f, fcntl.LOCK_EX); "
                "print('held', flush=True); time.sleep(60)")
        self.bs.state_dir()
        p = self.popen([sys.executable, "-c", code, str(self.state / "target.lock")])
        self.assertEqual(p.stdout.readline().strip(), "held")
        return p

    def test_a_lock_left_by_a_dead_process_does_not_block(self):
        self.ready()
        p = self.hold_lock()
        p.kill()
        p.wait()
        self.assertTrue((self.state / "target.lock").exists())
        t0 = time.monotonic()
        r = self.cc1("stop")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(time.monotonic() - t0, 5)

    def test_a_lock_kept_by_a_live_process_is_a_refusal_not_a_wait_without_end(self):
        self.ready()
        p = self.hold_lock()
        t0 = time.monotonic()
        r = self.cc1("stop", extra={"CC1_LOCK_TIMEOUT_S": "1"})
        self.assertLess(time.monotonic() - t0, 8)
        self.assertEqual(r.returncode, 1)
        self.assertIn("held the state lock", r.stderr)
        self.assertEqual(mutating(self.calls()), [])
        self.assertTrue((self.root / "running").exists())
        p.kill()

    def test_an_action_whose_process_died_is_unknown_and_the_owner_commands_refuse(self):
        self.ready()
        self.busy_with("replay", pid=self.dead_pid())
        self.clear_calls()
        for cmd in ("stop", "start", "reset", "stop-vstatd"):
            r = self.cc1(cmd)
            self.assertEqual(r.returncode, 1, cmd)
            self.assertIn("reconcile", r.stderr.lower(), cmd)
        self.assertEqual(mutating(self.calls()), [])
        self.assertEqual(self.bs.target()["state"], "unknown")

    def test_the_command_under_hold_has_the_lock_and_others_wait(self):
        self.ready()
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import benchstate as bs\n"
                "with bs.locked():\n    print(bs.holds_lock(), bs.target()['state'], flush=True)\n")
        r = subprocess.run([sys.executable, str(GATE), "hold", "--", sys.executable, "-c", code, str(BENCH / "lib")],
                           env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "True known"), r.stderr)
        r = subprocess.run([sys.executable, str(GATE), "held"], env=self.env, capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 1)  # outside hold

    def test_owner_commands_after_an_interrupted_action_do_not_wait_for_themselves(self):
        self.ready()
        self.busy_with("deploy", pid=self.dead_pid())  # hold() turns it unknown with the lock held
        t0 = time.monotonic()
        r = self.cc1("reset", timeout=20)
        self.assertEqual(r.returncode, 1)
        self.assertIn("reconcile", r.stderr)
        self.assertLess(time.monotonic() - t0, 5)

if __name__ == "__main__":
    unittest.main(verbosity=2)
