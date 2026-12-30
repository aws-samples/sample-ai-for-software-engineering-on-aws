"""GET /readiness (D10): the default team's checklist for the empty board, with a stand-in scenario folder, Docker and
doctor.sh. The probes run in the background; a request never waits for them and the bench state is only read."""

import asyncio
import json
import logging
import sys
import time
from types import SimpleNamespace

from http_fakes import AppRoute, FakeWeb, call, owner_check
from teamkit import FakeManager, mod

service, handlers, constants, paths = mod("service"), mod("handlers"), mod("constants"), mod("paths")
checks_mod = mod("checks")
shown = mod("display").View().text  # replies write the home folder ~ (display.py)

DOCKER = f"""#!{sys.executable}
import sys
if sys.argv[1] == "volume":
    print("Error response from daemon: get " + sys.argv[-1] + ": no such volume", file=sys.stderr)
else:
    print("Error: No such image: " + sys.argv[-1], file=sys.stderr)
sys.exit(1)
"""



def scenario(tmp_path, monkeypatch):
    sample = tmp_path / "sample"
    for d in ("checks", "reference-project/tools", "bench", "twin/tools"):
        (sample / d).mkdir(parents=True)
    (sample / "docker").write_text(DOCKER, encoding="utf-8")
    (sample / "docker").chmod(0o755)
    (sample / "bench" / "console.py").write_text("", encoding="utf-8")
    team = json.loads(constants.TEAM_FILE.read_text(encoding="utf-8"))
    team["check_runner"]["docker"][0] = "${sample}/docker"
    bench = tmp_path / "robot-bench"
    team["robot"].update({k: str(bench / v) for k, v in (
        ("state", "state"), ("flash", "flash.bin"), ("bootloader", "mcuboot"), ("key", "keys/k.pem"),
        ("manifest_key", "keys/k.pub.pem"), ("python", "venv/bin/python"), ("imgtool", "venv/bin/imgtool"))})
    team_file = tmp_path / "team" / "team-rb1.json"
    team_file.parent.mkdir()
    team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    (data / paths.SAMPLE_FILE).write_text(json.dumps({"sample": str(sample)}), encoding="utf-8")
    ctx = SimpleNamespace(name="rb1-team", logger=logging.getLogger("kcteam-test"), data_dir=str(data))
    svc = service.Service(ctx, manager=FakeManager(), work_root=tmp_path / "work", tick_s=60, team_file=team_file)
    return svc, handlers.build_routes(svc, AppRoute, web=FakeWeb, is_owner=owner_check), sample, bench


def snapshot(d):
    return sorted((str(p.relative_to(d)), p.read_bytes()) for p in d.rglob("*") if p.is_file())


def test_readiness_is_owner_only(tmp_path, monkeypatch):
    svc, routes, _, _ = scenario(tmp_path, monkeypatch)

    async def go():
        for method, path in (("GET", "/readiness"), ("POST", "/readiness/doctor")):
            assert (await call(routes, method, path, user=None)).status == 401, path
            r = await call(routes, method, path, owner=False)
            assert (r.status, r.code) == (403, "owner_only"), path

    asyncio.run(go())


def test_the_checklist_answers_at_once_and_says_what_to_run(tmp_path, monkeypatch):
    """D2 readiness: the checks, the build and twin images, the bench's Python, the bootloader and its record, the
    two keys, the flash file, the bench state, the twin version and the console; nothing of rehearsal/ (D9)."""
    svc, routes, sample, bench = scenario(tmp_path, monkeypatch)

    async def go():
        try:
            t0 = time.monotonic()
            r = await call(routes, "GET", "/readiness")
            assert r.status == 200 and time.monotonic() - t0 < 1.0 and r.body["board_decides"] is False
            assert r.body["team"] == "AIDLC-Robot团队" and r.body["error"] == ""
            keys = [i["key"] for i in r.body["items"]]
            images = ["image:rb1-build", "image:rb1-twin", "image:rb1-twin-fidelity"]
            assert keys == ["knowledge", "checks", *images, "python", "bootloader", "key", "manifest_key", "flash",
                            "bench_state", "twin_version", "console"]
            for _ in range(100):
                await asyncio.sleep(0.05)
                items = {i["key"]: i for i in (await call(routes, "GET", "/readiness")).body["items"]}
                if all(items[k]["ok"] is not None for k in images):
                    break
            assert items["knowledge"]["ok"] is None  # Kiro Crew's sources not read yet
            assert items["checks"]["ok"] is False and "build.sh" in items["checks"]["detail"]
            assert items["image:rb1-build"]["ok"] is False and items["image:rb1-build"]["detail"] == "镜像不在本机"
            assert items["image:rb1-build"]["command"] == (
                f"docker build -t rb1-build {shown(str(sample))}/reference-project/tools/")
            assert items["image:rb1-twin"]["command"] == f"docker build -t rb1-twin {shown(str(sample))}/twin/tools/"
            # fidelity and twin run in the twin's image with PyArrow, built on rb1-twin (so listed after it)
            fid = items["image:rb1-twin-fidelity"]
            assert fid["ok"] is False and fid["detail"] == "镜像不在本机"
            assert fid["command"] == f"docker build -t rb1-twin-fidelity {shown(str(sample))}/twin/fidelity/"
            assert items["python"]["ok"] is False and "imgtool==2.5.0" in items["python"]["command"]
            assert items["bootloader"]["ok"] is False and "build-mcuboot.sh" in items["bootloader"]["command"]
            assert items["key"]["ok"] is False and items["manifest_key"]["ok"] is False
            assert items["flash"]["ok"] is False and items["bench_state"]["ok"] is False
            assert items["twin_version"]["ok"] is False and items["console"]["ok"] is None
            assert "console.py --lang zh" in items["console"]["command"]
            assert not any("rehearsal" in json.dumps(i) for i in items.values())

            for f in ("venv/bin/python", "venv/bin/imgtool", "keys/k.pem", "keys/k.pub.pem", "flash.bin",
                      "mcuboot/bootloader-record.json"):
                (bench / f).parent.mkdir(parents=True, exist_ok=True)
                (bench / f).write_text("x", encoding="utf-8")
            (bench / "state").mkdir()
            (bench / "state" / "target.json").write_text(json.dumps({"state": "unknown", "why": "killed"}),
                                                         encoding="utf-8")
            svc.crew["knowledge"] = [{"name": "rb1", "item_count": 14, "sync_status": "synced"}]
            before = snapshot(bench / "state")
            items = {i["key"]: i for i in (await call(routes, "GET", "/readiness")).body["items"]}
            for k in ("python", "bootloader", "key", "manifest_key", "flash", "bench_state", "knowledge"):
                assert items[k]["ok"] and items[k]["command"] == "", k
            assert items["target"]["ok"] is False and items["target"]["detail"] == "unknown：killed"
            assert items["target"]["command"].endswith("console.py reconcile")
            assert snapshot(bench / "state") == before  # read only
        finally:
            await svc.stop()

    asyncio.run(go())


def test_without_a_scenario_folder_the_checklist_says_why(tmp_path, monkeypatch):
    svc, routes, _, _ = scenario(tmp_path, monkeypatch)
    (tmp_path / "data" / paths.SAMPLE_FILE).write_text(json.dumps({"sample": str(tmp_path / "moved")}), encoding="utf-8")

    async def go():
        r = await call(routes, "GET", "/readiness")
        assert r.status == 200 and r.body["items"] == [] and "setup.sh" in r.body["error"]

    asyncio.run(go())


def test_the_checklist_lists_the_requests_waiting_at_the_console(tmp_path, monkeypatch):
    """D5: the board lists each pending console request with the console command that decides it; it decides none."""
    svc, routes, sample, bench = scenario(tmp_path, monkeypatch)
    state = bench / "state"
    (state / "requests").mkdir(parents=True)
    now = time.time()
    req = {"id": "20261214T094307-flash-ac78", "action": "flash", "digest": "bc93723c0cb02e054acc5f25705b61a4",
           "detail": "", "requested_at": "2026-12-14T01:43:07.000Z", "requested_by": "rb1-team r1", "expires": now + 200}
    (state / "requests" / f"{req['id']}.json").write_text(json.dumps(req), encoding="utf-8")
    old = {**req, "id": "20261214T094046-flash-2570", "expires": now - 10}  # timed out: not listed
    (state / "requests" / f"{old['id']}.json").write_text(json.dumps(old), encoding="utf-8")
    done = {**req, "id": "20261214T090000-move-0001"}  # decided: not listed
    (state / "requests" / f"{done['id']}.json").write_text(json.dumps(done), encoding="utf-8")
    (state / "decisions").mkdir()
    (state / "decisions" / f"{done['id']}.json").write_text("{}", encoding="utf-8")
    before = snapshot(state)

    async def go():
        try:
            return (await call(routes, "GET", "/readiness")).body["pending"]
        finally:
            await svc.stop()

    pending = asyncio.run(go())
    assert [p["id"] for p in pending] == [req["id"]]
    p = pending[0]
    assert p["action"] == "flash" and p["requested_by"] == "rb1-team r1" and 190 <= p["left_s"] <= 200
    assert p["approve"].endswith(f"console.py approve {req['id']} --digest bc93723c0cb0")
    assert p["refuse"].endswith(f"console.py refuse {req['id']} --reason <原因>")
    assert "RB1_BENCH_STATE=" in p["approve"]
    assert snapshot(state) == before  # read only
