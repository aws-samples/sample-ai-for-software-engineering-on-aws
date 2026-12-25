#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""bench/cc1.sh's owner commands (start, stop, reset, stop-vstatd) and the physical actions, with a stand-in docker
and a bench state directory of the test's own. No QEMU, no Docker: the PATH the script gets has the stand-in and
/usr/bin and /bin only, and setUp checks that `docker` is the stand-in before anything runs.

    python3 bench/tests/test_cc1_lock.py
"""
import importlib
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
import json, os, pathlib, sys, time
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
    (root / "running").unlink(missing_ok=True)
elif cmd == "run":
    (root / "running").touch()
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
            print(f"{digest}  /usr/bin/vstatd")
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
        for step in ("rm", "replay"):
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

    def test_a_signal_to_the_owner_commands_pid_reaches_the_command(self):
        self.ready()
        owner = self.cc1_async("stop", extra={"FAKE_PAUSE": "rm"})
        self.wait_for("stop at docker rm", lambda: (self.root / "at-rm").exists())
        owner.terminate()  # the pid the caller has: after the exec, gate.py hold
        out, err = owner.communicate(timeout=10)
        self.assertNotIn("Traceback", err)
        (self.root / "go-rm").touch()
        time.sleep(1)
        self.assertEqual(self.bs.target()["state"], "known")  # the script did not go on to `gate off`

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
