# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""What the gate tests share: signed images and manifests made with the bench's test key, a check-results directory
in the format of checks/README.md (build plan item 5, #72) standing in for real check results, a state directory and
a flash file per test, and a person at the console who answers requests.

Inputs, from the environment (bench/README.md):
    RB1_KEY             the bench's ECDSA P-256 test key, private: it signs the images and the manifests here, standing
                        in for the build server's signing step (build plan item 6)
    RB1_CANDIDATES      rehearsal/seed-checks/make-candidates.sh's output: <name>/build-cm3/rb1_fw.bin
    RB1_BOOTLOADER_DIR  bootloader.bin and bootloader-record.json (QEMU tests only)
    RB1_WORK            where flash files, state directories and logs go (default: a temporary folder)
    QEMU, IMGTOOL       the emulator and the signing tool
"""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import unittest

LIB = pathlib.Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(LIB.parent))
import console  # noqa: E402
import gate  # noqa: E402
import manifest as mf  # noqa: E402
import robotstate as rs  # noqa: E402
from gate import board  # noqa: E402

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

COMMIT = "0123456789abcdef0123456789abcdef01234567"
TWIN = "rb1-twin-test0000"
ENV = {}


def setup(need_qemu=False):
    need = ["RB1_KEY", "RB1_CANDIDATES"] + (["RB1_BOOTLOADER_DIR"] if need_qemu else [])
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        raise unittest.SkipTest(f"set {', '.join(missing)} (see bench/tests/fixtures.py)")
    if "tmp" in ENV:
        return
    ENV["tmp"] = tempfile.TemporaryDirectory(prefix="rb1-gate-tests-")
    ENV["work"] = pathlib.Path(os.environ.get("RB1_WORK") or ENV["tmp"].name)
    ENV["work"].mkdir(parents=True, exist_ok=True)
    ENV["key"] = pathlib.Path(os.environ["RB1_KEY"])
    priv = serialization.load_pem_private_key(ENV["key"].read_bytes(), password=None)
    ENV["pub"] = pathlib.Path(ENV["tmp"].name) / "manifest-key.pub.pem"
    ENV["pub"].write_bytes(priv.public_key().public_bytes(serialization.Encoding.PEM,
                                                          serialization.PublicFormat.SubjectPublicKeyInfo))
    other = ec.generate_private_key(ec.SECP256R1())
    ENV["other_key"] = pathlib.Path(ENV["tmp"].name) / "other.pem"
    ENV["other_key"].write_bytes(other.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                     serialization.NoEncryption()))
    cand = pathlib.Path(os.environ["RB1_CANDIDATES"])
    ENV["bin"] = {n: cand / n / "build-cm3" / "rb1_fw.bin" for n in ("baseline", "travel-term", "long-multiply")}
    # Signed once: (name, sequence) -> the slot image. ECDSA signatures differ between signings.
    ENV["signed"] = {}


def teardown():
    if "tmp" in ENV:
        ENV.pop("tmp").cleanup()


def signed(name, seq, confirm=False):
    k = (name, seq, confirm)
    if k not in ENV["signed"]:
        ENV["signed"][k] = board.sign(ENV["bin"][name], ENV["key"], seq, confirm=confirm)
    return ENV["signed"][k]


class GateCase(unittest.TestCase):
    """A state directory, a flash file with `baseline` sequence 1 confirmed in the primary slot, the robot in a safe
    state, the lease, and passing check results."""

    factory = ("baseline", 1)

    def setUp(self):
        name = self.id().rsplit(".", 1)[-1]
        self.dir = ENV["work"] / name
        self.dir.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(self.dir / "state", ignore_errors=True)  # a rerun with the same RB1_WORK starts clean
        self.env = {"RB1_BENCH_STATE": str(self.dir / "state"), "RB1_FLASH": str(self.dir / "flash.bin"),
                    "RB1_MANIFEST_KEY": str(ENV["pub"]), "RB1_TWIN_VERSION": TWIN, "RB1_APPROVAL_TIMEOUT_S": "30"}
        self._saved = {k: os.environ.get(k) for k in list(self.env) + ["RB1_TRIAL_TIMEOUT_S", "RB1_SECTOR_WRITE_S",
                                                                        "RB1_LEASE"]}
        os.environ.update(self.env)
        self.flash = pathlib.Path(self.env["RB1_FLASH"])
        board.new_flash(self.flash)
        board.write_slot(self.flash, board.PRIMARY_OFF, signed(*self.factory, confirm=True))
        self.calibration = gate.calibration(self.flash)
        rs.set_robot("alice (test)", voltage_v=8.0, moving=False, on_stand=True, person_present=True,
                     motion_switch=False)
        self.token = rs.acquire_lease("agent session (test)")["token"]
        os.environ["RB1_LEASE"] = self.token  # for gate.py run as a command
        self.threads, self.stop = [], threading.Event()

    def tearDown(self):
        self.stop.set()
        for th in self.threads:
            th.join(timeout=60)
        for p in (rs.state_dir() / "requests").glob("*.json"):  # gate processes of requests that returned at once
            pid = (rs.read_json(p) or {}).get("pid")
            if pid and pid != os.getpid():
                board._Running(pid, marker=str(LIB / "gate.py")).kill()
        gate.stop_qemu(self.flash)
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if self._outcome.success and not os.environ.get("RB1_KEEP_FLASH"):
            for p in self.dir.rglob("*.bin"):
                p.unlink()

    # ---- inputs ----

    def image(self, name, seq):
        p = self.dir / f"{name}-{seq}.signed.bin"
        p.write_bytes(signed(name, seq))
        return p

    def manifest(self, name, seq, key=None, edit=None, drop=None, build_from=None, payload=None):
        """A manifest envelope for the image of (name, seq), signed with the bench's key (or key); edit changes
        fields before signing, drop removes one."""
        m = mf.build(payload or signed(name, seq), ENV["bin"][build_from or name].read_bytes(), seq)
        if edit:
            m.update(edit)
        if drop:
            m.pop(drop)
        env = mf.sign(m, key or ENV["key"])
        p = self.dir / f"{name}-{seq}.manifest.json"
        p.write_text(json.dumps(env, indent=1))
        return p

    def results(self, name, change=None, tag=""):
        """Check results in the format of checks/README.md, all PASS for COMMIT; change(check, result) edits one."""
        d = self.dir / f"results-{name}{tag}"
        d.mkdir(exist_ok=True)
        for c in gate.CHECKS:
            r = {"check": c, "verdict": "PASS", "commit": COMMIT, "local": False, "tier": None, "inputs": {},
                 "details": {}, "reasons": [], "tools": {}, "started": rs.utc(), "ended": rs.utc()}
            if c == "build":
                r["details"]["artifacts"] = {"controller_image": {
                    "path": str(ENV["bin"][name]), "sha256": mf.sha256(ENV["bin"][name].read_bytes())}}
            if c in ("fidelity", "twin"):
                r["tier"], r["details"]["twin_version"] = "simulation", TWIN
            if change:
                r = change(c, r)
            if r is not None:
                (d / f"{c}.json").write_text(json.dumps(r, indent=1))
        return d

    def request_flash(self, name, seq, **kw):
        return gate.flash(self.manifest(name, seq, **kw), self.image(name, seq), self.results(name), self.token)

    # ---- the person at the console ----

    def answer(self, verdict="approved", prefix=None, action="flash", after=0.0, count=1):
        """A person at the console answers the next `count` requests for `action` in a thread."""
        def run():
            done, end = 0, time.time() + 120
            while done < count and time.time() < end and not self.stop.is_set():
                for q in rs.pending():
                    if action and q["action"] != action:
                        continue
                    time.sleep(after)
                    rs.decide(q["id"], verdict, "alice (test)", "refused in a test",
                              digest_prefix=prefix or q["digest"][:8])
                    done += 1
                time.sleep(0.05)
        th = threading.Thread(target=run, daemon=True)
        th.start()
        self.threads.append(th)
        return th

    # ---- assertions ----

    def assertCalibration(self):
        self.assertEqual(gate.calibration(self.flash), self.calibration, "the calibration area changed")

    def events(self, event):
        return [e for e in rs.records() if e["event"] == event]

    def assertRefused(self, fn, text):
        before = self.flash.read_bytes()
        with self.assertRaises(rs.GateError) as cm:
            fn()
        self.assertIn(text, str(cm.exception))
        self.assertEqual(self.flash.read_bytes(), before, "a refused request changed the flash")
        self.assertFalse(self.events("write"), "a refused request wrote")
        self.assertIn(text, self.events("gate")[-1]["why"])
        return str(cm.exception)
