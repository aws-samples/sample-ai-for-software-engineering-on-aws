"""设置 (GET / POST /settings): the app's own settings.json, the dashboard owner's alone, checked before it is
saved, and what the team a run gets looks like afterwards. The servers' own configuration files are only read: this
test writes them by hand and checks that the app leaves them byte for byte as they were. There is no baseline and no
``board_decides`` here (D2, D5): those in-vehicle tests are not copied.
"""

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace

from http_fakes import AppRoute, FakeWeb, call, owner_check
from teamkit import FakeManager, mod

service, handlers, constants, paths = mod("service"), mod("handlers"), mod("constants"), mod("paths")
settings_mod, servers_mod = mod("settings"), mod("servers")
shown = mod("display").View().text  # replies write the home folder as ~ (display.py)
SERVERS = ("build", "twin", "robot")


def scenario(tmp_path, monkeypatch):
    """The app with the shipped team file, a stand-in scenario folder and the three servers' configuration files."""
    sample = tmp_path / "sample"
    for d in ("checks", "reference-project", "bench"):
        (sample / d).mkdir(parents=True)
    (sample / "bench" / "console.py").write_text("", encoding="utf-8")
    team = json.loads(constants.TEAM_FILE.read_text(encoding="utf-8"))
    team_file = tmp_path / "team" / "team-rb1.json"
    team_file.parent.mkdir()
    team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")
    server = tmp_path / "server"
    server.mkdir()
    for name in SERVERS:
        (server / f"{name}.toml").write_text(f'[paths]\nstate = "{tmp_path}/server/{name}-state"\n', encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    (data / paths.SAMPLE_FILE).write_text(json.dumps({"sample": str(sample)}), encoding="utf-8")
    monkeypatch.setenv("RB1_BENCH_STATE", str(tmp_path / "bench-state"))
    ctx = SimpleNamespace(name="rb1-team", logger=logging.getLogger("kcteam-test"), data_dir=str(data))
    svc = service.Service(ctx, manager=FakeManager(), work_root=tmp_path / "work", tick_s=60, team_file=team_file)
    return svc, handlers.build_routes(svc, AppRoute, web=FakeWeb, is_owner=owner_check), server


def post(routes, body, **kw):
    return call(routes, "POST", "/settings", json_body=body, **kw)


def executable(path: Path) -> str:
    """A stand-in Docker command: an executable file at *path*."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def conf_of(team, which):
    words = team["servers"][which]
    return words[words.index("--config") + 1]


def test_with_no_settings_file_the_defaults_are_the_team_files(tmp_path, monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)

    async def go():
        r = await call(routes, "GET", "/settings")
        assert r.status == 200
        got, dflt = r.body["settings"], r.body["defaults"]
        assert got == dflt and r.body["dropped"] == [] and r.body["release"] is None
        assert got["mode"] == "direct" and set(got) == {"mode", "server_configs", "twin_version", "docker"}
        assert got["server_configs"] == {k: shown(f"~/workplace/rb1-team/server/{k}.toml") for k in SERVERS}
        assert got["twin_version"] == "" and got["docker"] == {"runner": "", "host": ""}
        assert "board_decides" not in got and "baseline" not in got  # D5: console only; D2: no log comparison
        team, _ = await asyncio.to_thread(svc._default_team)
        assert team["connectors"] == "direct" and team["check_runner"]["docker"][0] == "docker"
        assert not servers_mod.on(team)

    asyncio.run(go())


def test_saving_changes_what_the_next_run_gets_and_leaves_the_server_configs_alone(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)
    before = {p.name: p.read_bytes() for p in server.glob("*.toml")}
    podman = executable(tmp_path / "opt" / "podman" / "bin" / "docker")

    async def go():
        confs = {k: str(server / f"{k}.toml") for k in SERVERS}
        body = {"settings": {"mode": "servers", "server_configs": confs, "twin_version": "rb1-twin-0123456789ab",
                             "docker": {"runner": podman, "host": "tcp://bench.example:2375"},
                             "board_decides": True, "a_key_this_version_does_not_know": 1}}
        r = await post(routes, body)
        assert r.status == 200 and r.body["ok"] is True
        got = r.body["settings"]
        assert "a_key_this_version_does_not_know" not in got and "board_decides" not in got  # unknown keys dropped
        assert got["mode"] == "servers" and got["twin_version"] == "rb1-twin-0123456789ab"
        assert got["docker"] == {"runner": shown(podman), "host": "tcp://bench.example:2375"}
        kept = json.loads((svc.data_dir / "settings.json").read_text(encoding="utf-8"))
        assert kept["mode"] == "servers" and kept["server_configs"] == confs and "board_decides" not in kept
        team, _ = await asyncio.to_thread(svc._default_team)
        assert servers_mod.on(team)
        assert {k: conf_of(team, k) for k in SERVERS} == confs
        assert team["robot"]["twin_version"] == "rb1-twin-0123456789ab"
        assert team["check_runner"]["docker"][:4] == [podman, "-H", "tcp://bench.example:2375", "run"]
        r = await call(routes, "GET", "/settings")
        assert r.body["settings"] == got and r.body["defaults"]["mode"] == "direct"
        assert {p.name: p.read_bytes() for p in server.glob("*.toml")} == before  # never written by the app

    asyncio.run(go())


def test_what_does_not_hold_up_is_refused_and_nothing_is_written(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)

    async def go():
        for patch, said in (({"mode": "sideways"}, "「模式」只能是 direct 或 servers"),
                            ({"server_configs": {"build": "server/build.toml"}}, "要写绝对路径"),
                            ({"server_configs": {"twin": "/x/" + "x" * 600 + ".toml"}}, "太长了"),
                            ({"server_configs": {"robot": '/tmp/a.toml\nstate = "/x"'}}, "不能用的字符"),
                            ({"twin_version": "twin-1"}, "rb1-twin- 加 12 位十六进制"),
                            ({"docker": {"host": "bench.example:2375"}}, "要以 unix://"),
                            ({"docker": {"host": "tcp://bench.example:2375\nx"}}, "不能用的字符"),
                            ({"docker": {"runner": "docker"}}, "要写绝对路径"),
                            ({"docker": {"runner": "/usr/local/bin/doc\nker"}}, "不能用的字符")):
            r = await post(routes, {"settings": {**patch}})
            assert (r.status, r.code) == (400, "invalid_settings"), patch
            assert any(said in p for p in r.body["problems"]), (patch, r.body["problems"])
            assert not (svc.data_dir / "settings.json").exists(), patch
        r = await post(routes, {"settings": {"server_configs": {k: "" for k in SERVERS}}})
        assert (r.status, r.code) == (400, "invalid_settings")
        assert sum("不能留空" in p for p in r.body["problems"]) == 3
        assert not (svc.data_dir / "settings.json").exists()

    asyncio.run(go())


def test_a_server_configuration_file_must_be_a_toml_file(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)

    async def go():
        for name in ("build.conf", "build.toml.bak", "build"):
            r = await post(routes, {"settings": {"server_configs": {"build": str(server / name)}}})
            assert (r.status, r.code) == (400, "invalid_settings"), name
            assert r.body["problems"] == ["「build 服务器的配置文件」要是 .toml 文件"], name
            assert not (svc.data_dir / "settings.json").exists(), name
        r = await post(routes, {"settings": {"server_configs": {"robot": "~/elsewhere/robot.toml"}}})
        assert r.status == 200 and r.body["settings"]["server_configs"]["robot"] == "~/elsewhere/robot.toml"

    asyncio.run(go())


def test_defaults_apply_and_check_stand_on_their_own():
    """settings.py without the service: the team file's defaults, a value sent back unchanged, and apply()."""
    team = json.loads(constants.TEAM_FILE.read_text(encoding="utf-8"))
    dflt = settings_mod.defaults(team)
    assert settings_mod.check(dict(dflt), team) == (dflt, [])
    changed = {**dflt, "mode": "servers", "docker": {"runner": "", "host": "unix:///tmp/d.sock"}}
    out = settings_mod.apply(team, changed)
    assert team["connectors"] == "direct" and out["connectors"] == "servers"
    assert out["check_runner"]["docker"][:3] == ["docker", "-H", "unix:///tmp/d.sock"]
    for k in SERVERS:
        assert out["servers"][k][-2:] == team["servers"][k][-2:]
    twice = settings_mod.apply(settings_mod.apply(team, changed), changed)  # applied again: one -H, not two
    assert twice["check_runner"]["docker"].count("-H") == 1
    assert out["robot"]["twin_version"] == team["robot"]["twin_version"]  # no twin version set: the team file's


def test_a_stored_setting_that_no_longer_holds_up_is_said_on_the_page_not_dropped_silently(tmp_path, monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)

    async def go():
        assert (await call(routes, "GET", "/settings")).body["dropped"] == []
        (svc.data_dir / "settings.json").write_text(json.dumps({"twin_version": "old", "mode": "servers"}),
                                                    encoding="utf-8")
        r = await call(routes, "GET", "/settings")
        assert r.body["settings"]["twin_version"] == r.body["defaults"]["twin_version"]
        assert r.body["settings"]["mode"] == "servers"  # what still holds is kept
        [said] = r.body["dropped"]
        assert "「孪生版本」" in said
        (svc.data_dir / "settings.json").write_text("{ not json", encoding="utf-8")
        r = await call(routes, "GET", "/settings")
        assert r.body["settings"] == r.body["defaults"] and "settings.json 读不了" in r.body["dropped"][0]
        r = await post(routes, {"settings": {"mode": "servers"}})
        assert r.status == 200 and r.body["dropped"] == []
        assert (await call(routes, "GET", "/settings")).body["dropped"] == []

    asyncio.run(go())


def test_settings_json_keeps_only_the_fields_that_differ_from_the_team_file(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)
    file = svc.data_dir / "settings.json"

    async def go():
        dflt = (await call(routes, "GET", "/settings")).body["defaults"]
        r = await post(routes, {"settings": dict(dflt)})  # the page sends every field back
        assert r.status == 200 and r.body["settings"] == dflt
        kept = {"docker": {"runner": "", "host": ""}}  # stored every time (the next test)
        assert json.loads(file.read_text(encoding="utf-8")) == kept
        twin = str(server / "twin.toml")
        r = await post(routes, {"settings": {"mode": "servers", "server_configs": {**dflt["server_configs"],
                                                                                   "twin": twin}}})
        assert r.status == 200
        assert json.loads(file.read_text(encoding="utf-8")) == {"mode": "servers", "server_configs": {"twin": twin},
                                                                **kept}
        # a default the team file changes later is followed, as it is not pinned in settings.json
        team = json.loads(svc.team_file.read_text(encoding="utf-8"))
        team["robot"]["twin_version"] = "rb1-twin-aaaaaaaaaaaa"
        svc.team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")
        got = (await call(routes, "GET", "/settings")).body
        assert got["settings"]["twin_version"] == "rb1-twin-aaaaaaaaaaaa" and got["dropped"] == []
        assert got["settings"]["server_configs"]["twin"] == shown(twin)

    asyncio.run(go())


def test_the_security_switches_saved_equal_to_the_default_stay_as_saved_when_the_default_changes(tmp_path,
                                                                                               monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    real = settings_mod.defaults

    async def go():
        dflt = (await call(routes, "GET", "/settings")).body["defaults"]
        assert (await post(routes, {"settings": dflt})).status == 200  # saved as the defaults are
        runner = executable(tmp_path / "bin" / "other-docker")
        monkeypatch.setattr(settings_mod, "defaults",
                            lambda t: {**real(t), "docker": {"runner": runner, "host": "tcp://alice-box:2375"}})
        got = (await call(routes, "GET", "/settings")).body
        assert got["defaults"]["docker"]["host"] == "tcp://alice-box:2375"
        assert got["settings"]["docker"] == {"runner": "", "host": ""} and got["dropped"] == []
        assert json.loads((svc.data_dir / "settings.json").read_text(encoding="utf-8")) == {
            "docker": {"runner": "", "host": ""}}

    asyncio.run(go())


def test_settings_are_the_dashboard_owners_alone(tmp_path, monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)

    async def go():
        for method in ("GET", "POST"):
            assert (await call(routes, method, "/settings", user=None)).status == 401, method
            r = await call(routes, method, "/settings", owner=False)
            assert (r.status, r.code) == (403, "owner_only"), method
            r = await call(routes, method, "/settings", app="rb1-team")
            assert (r.status, r.code) == (403, "app_token_forbidden"), method
        assert not (svc.data_dir / "settings.json").exists()  # a refused request writes nothing

    asyncio.run(go())


def test_a_team_file_without_servers_cannot_be_switched_to_servers_mode(tmp_path, monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    team = json.loads(svc.team_file.read_text(encoding="utf-8"))
    team.pop("servers")
    svc.team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")

    async def go():
        r = await post(routes, {"settings": {"mode": "servers"}})
        assert (r.status, r.code) == (400, "invalid_settings")
        assert any("没有 servers" in p for p in r.body["problems"])
        assert not (svc.data_dir / "settings.json").exists()

    asyncio.run(go())


def test_a_settings_file_that_cannot_be_read_falls_back_to_the_team_file(tmp_path, monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    (svc.data_dir / "settings.json").write_text("{ not json", encoding="utf-8")

    async def go():
        r = await call(routes, "GET", "/settings")
        assert r.status == 200 and r.body["settings"] == r.body["defaults"] and r.body["settings"]["mode"] == "direct"
        team, _ = await asyncio.to_thread(svc._default_team)
        assert team["connectors"] == "direct"

    asyncio.run(go())


def test_the_docker_command_must_be_an_executable_file(tmp_path, monkeypatch):
    """From the review of #57: the runner is run with every check, so a directory or a file that cannot be executed
    is refused; an executable file holds."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    plain = tmp_path / "bin" / "docker-plain"
    plain.parent.mkdir()
    plain.write_text("", encoding="utf-8")

    async def go():
        for value in (str(tmp_path / "bin"), str(plain), str(tmp_path / "bin" / "missing")):
            r = await post(routes, {"settings": {"docker": {"runner": value}}})
            assert (r.status, r.code) == (400, "invalid_settings"), value
            assert any("不是一个能执行的文件" in p for p in r.body["problems"]), (value, r.body["problems"])
        good = executable(tmp_path / "bin" / "docker")
        r = await post(routes, {"settings": {"docker": {"runner": good}}})
        assert r.status == 200 and r.body["settings"]["docker"]["runner"] == shown(good)

    asyncio.run(go())


def test_a_save_that_fails_leaves_the_old_file_and_no_temporary_one(tmp_path):
    """settings.save: written to a temporary file, synced, then renamed; one that fails half-way is removed."""
    path = tmp_path / "settings.json"
    settings_mod.save(path, {"mode": "direct"})
    try:
        settings_mod.save(path, {"mode": object()})  # json cannot write it
    except TypeError:
        pass
    else:
        raise AssertionError("save wrote what json cannot")
    assert json.loads(path.read_text(encoding="utf-8")) == {"mode": "direct"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.json"]
