"""设置 (GET / POST /settings): the app's own settings.json, the dashboard owner's alone, checked before it is
saved, and what the team a run gets looks like afterwards. The servers' own configuration files are only read: this
test writes one by hand and checks that the app leaves it byte for byte as it was.
"""

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from http_fakes import AppRoute, FakeWeb, call, owner_check
from teamkit import SPELLINGS, FakeManager, mod, spelled, spelled_alike

service, handlers, constants, paths = mod("service"), mod("handlers"), mod("constants"), mod("paths")
settings_mod, servers_mod = mod("settings"), mod("servers")
readiness_mod = mod("readiness")
shown = mod("display").View().text  # replies write the home folder as ~ (display.py)

BUILD_TOML = """\
[paths]
workspace = "{root}/server/worktree"
state = "{root}/server/build-state"
triage = "{root}/server/triage/triage.json"
checks = "{root}/sample/checks"

[sandbox]
runner = "docker"
image = "vstatd-build"
"""

BENCH_TOML = """\
[paths]
bench = "{root}/sample/bench"
state = "{root}/server/bench-state"
baseline = "{root}/server/baseline"
triage = "{root}/server/triage/triage.json"
"""


def scenario(tmp_path, monkeypatch):
    """The app with the shipped team file, a stand-in scenario folder and both servers' configuration files."""
    sample = tmp_path / "sample"
    for d in ("checks", "reference-project", "bench/own-baseline"):
        (sample / d).mkdir(parents=True)
    (sample / "bench" / "console.py").write_text("", encoding="utf-8")
    team = json.loads(constants.TEAM_FILE.read_text(encoding="utf-8"))
    team_file = tmp_path / "team" / "team-vstatd.json"
    team_file.parent.mkdir()
    team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")
    server = tmp_path / "server"
    server.mkdir()
    for name, text in (("build.toml", BUILD_TOML), ("bench.toml", BENCH_TOML)):
        (server / name).write_text(text.format(root=tmp_path), encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    (data / paths.SAMPLE_FILE).write_text(json.dumps({"sample": str(sample)}), encoding="utf-8")
    monkeypatch.setenv("CC1_BENCH_STATE", str(tmp_path / "bench-state"))
    ctx = SimpleNamespace(name="vstatd-team", logger=logging.getLogger("kcteam-test"), data_dir=str(data))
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


def test_settings_are_the_dashboard_owners_alone(tmp_path, monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)

    async def go():
        for method in ("GET", "POST"):
            assert (await call(routes, method, "/settings", user=None)).status == 401, method
            r = await call(routes, method, "/settings", owner=False)
            assert (r.status, r.code) == (403, "owner_only"), method
            r = await call(routes, method, "/settings", app="vstatd-team")
            assert (r.status, r.code) == (403, "app_token_forbidden"), method
        assert not (svc.data_dir / "settings.json").exists()  # a refused request writes nothing

    asyncio.run(go())


def test_with_no_settings_file_the_defaults_are_the_team_files(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)

    async def go():
        r = await call(routes, "GET", "/settings")
        assert r.status == 200
        got, dflt = r.body["settings"], r.body["defaults"]
        assert got == dflt  # no file: nothing differs from the team file
        assert got["mode"] == "direct" and r.body["release"] is None  # direct mode reads no server configuration
        assert got["server_configs"] == {"build": shown("~/workplace/vstatd-team/server/build.toml"),
                                         "bench": shown("~/workplace/vstatd-team/server/bench.toml")}
        assert got["baseline"] == "${sample}/bench/baseline"
        assert got["docker"] == {"runner": "", "host": ""} and got["board_decides"] is False
        # the team a run would get is the team file as it is
        team, _ = await asyncio.to_thread(svc._default_team)
        assert team["connectors"] == "direct" and team["check_runner"]["docker"][0] == "docker"
        assert team["bench"]["baseline"] == str(tmp_path / "sample" / "bench" / "baseline")

    asyncio.run(go())


def test_saving_changes_what_the_next_run_gets_and_leaves_the_server_configs_alone(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)
    before = {p.name: p.read_bytes() for p in server.glob("*.toml")}
    podman = executable(tmp_path / "opt" / "podman" / "bin" / "docker")

    async def go():
        confs = {"build": str(server / "build.toml"), "bench": str(server / "bench.toml")}
        body = {"settings": {"mode": "servers",
                             "server_configs": confs,
                             "baseline": "${sample}/bench/own-baseline",
                             "docker": {"runner": podman, "host": "tcp://bench.example:2375"},
                             "board_decides": True,
                             "a_key_this_version_does_not_know": 1}}
        r = await post(routes, body)
        assert r.status == 200 and r.body["ok"] is True
        got = r.body["settings"]
        assert "a_key_this_version_does_not_know" not in got  # an unknown key is dropped
        assert got["mode"] == "servers" and got["board_decides"] is True
        assert got["docker"] == {"runner": shown(podman), "host": "tcp://bench.example:2375"}
        # written as one JSON object in the app's data directory; the reply writes the home folder as ~ (display.py)
        kept = json.loads((svc.data_dir / "settings.json").read_text(encoding="utf-8"))
        assert set(kept) == set(got) and kept["mode"] == "servers" and kept["board_decides"] is True
        assert kept["baseline"] == "${sample}/bench/own-baseline"  # ${sample} is kept: paths.py fills it in later
        assert got["baseline"] == "${sample}/bench/own-baseline"
        assert kept["server_configs"] == {"build": str(server / "build.toml"), "bench": str(server / "bench.toml")}
        # the team a run would get now carries every one of them
        team, _ = await asyncio.to_thread(svc._default_team)
        assert servers_mod.on(team) and servers_mod.board_decides(team) is True
        assert team["servers"]["build"][team["servers"]["build"].index("--config") + 1] == str(server / "build.toml")
        assert team["servers"]["bench"][team["servers"]["bench"].index("--config") + 1] == str(server / "bench.toml")
        assert team["bench"]["baseline"] == str(tmp_path / "sample" / "bench" / "own-baseline")
        words = team["check_runner"]["docker"]
        assert words[:4] == [podman, "-H", "tcp://bench.example:2375", "run"]
        # GET says the same, with the team file's values still beside them as the defaults
        r = await call(routes, "GET", "/settings")
        assert r.body["settings"] == got and r.body["defaults"]["mode"] == "direct"
        assert {p.name: p.read_bytes() for p in server.glob("*.toml")} == before  # never written by the app

    asyncio.run(go())


def test_what_does_not_hold_up_is_refused_and_nothing_is_written(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)

    async def go():
        for patch, said in (({"mode": "sideways"}, "「模式」只能是 direct 或 servers"),
                            ({"server_configs": {"build": "server/build.toml"}}, "要写绝对路径"),
                            ({"baseline": ""}, "不能留空"),
                            ({"docker": {"host": "bench.example:2375"}}, "要以 unix://"),
                            ({"docker": {"runner": "docker"}}, "要写绝对路径"),
                            ({"board_decides": "yes"}, "要是 true 或 false"),
                            ({"baseline": "x" * 600}, "太长了")):
            r = await post(routes, {"settings": {**patch}})
            assert (r.status, r.code) == (400, "invalid_settings"), patch
            assert any(said in p for p in r.body["problems"]), (patch, r.body["problems"])
            assert not (svc.data_dir / "settings.json").exists(), patch
        # an empty configuration file path is refused and the team file's stays
        r = await post(routes, {"settings": {"server_configs": {"build": "", "bench": ""}}})
        assert (r.status, r.code) == (400, "invalid_settings")
        assert sum("不能留空" in p for p in r.body["problems"]) == 2
        assert not (svc.data_dir / "settings.json").exists()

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


def test_the_release_inputs_of_the_build_server_are_read_and_the_lines_derived(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)
    conf = {"build": str(server / "build.toml"), "bench": str(server / "bench.toml")}

    async def go():
        body = {"settings": {"mode": "servers", "server_configs": conf}}
        r = await post(routes, body)
        rel = r.body["release"]
        assert r.status == 200 and rel["ok"] is False
        assert rel["missing"] == ["bench_results", "bench_runs", "bench_baseline"]
        assert rel["paste_lines"] == [f'bench_results = "{server / "bench-state"}/results"',
                                      f'bench_runs = "{server / "bench-state"}/runs"',
                                      f'bench_baseline = "{server / "baseline"}"']
        assert "release" in rel["detail"] and rel["config"] == shown(conf["build"])
        # 准备情况 carries the same item in servers mode (read only, no command of its own); items() alone, so that
        # this test starts no Docker or doctor.sh probe
        team, sample = await asyncio.to_thread(svc._default_team)
        rows = readiness_mod.items(team, svc.probes, None, {}, sample, 0.0,
                                   await asyncio.to_thread(svc._release_inputs))
        item = {i["key"]: i for i in rows}["release_inputs"]
        assert item["ok"] is False and item["command"] == "" and "设置" in item["detail"]

        # the three paths added by hand, in the server's own file (inside its [paths]): both say it is ready
        (server / "build.toml").write_text(
            BUILD_TOML.format(root=tmp_path).replace(
                '[sandbox]',
                f'bench_results = "{server / "bench-state"}/results"\n'
                f'bench_runs = "{server / "bench-state"}/runs"\n'
                f'bench_baseline = "{server / "baseline"}"\n\n[sandbox]'), encoding="utf-8")
        r = await call(routes, "GET", "/settings")
        assert r.body["release"]["ok"] is True and r.body["release"]["missing"] == []
        rows = readiness_mod.items(team, svc.probes, None, {}, sample, 0.0,
                                   await asyncio.to_thread(svc._release_inputs))
        assert {i["key"]: i for i in rows}["release_inputs"]["ok"] is True

        # a configuration file that is not there at all: the app cannot tell (ok None), and says why
        Path(server / "build.toml").unlink()
        r = await call(routes, "GET", "/settings")
        assert r.body["release"]["ok"] is None and "读不了" in r.body["release"]["detail"]

    asyncio.run(go())


def test_direct_mode_reads_no_server_configuration_and_shows_no_release_item(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)

    async def go():
        assert (await post(routes, {"settings": {"mode": "direct"}})).body["release"] is None
        team, sample = await asyncio.to_thread(svc._default_team)
        rows = readiness_mod.items(team, svc.probes, None, {}, sample, 0.0, None)
        assert "release_inputs" not in {i["key"] for i in rows}

    asyncio.run(go())


def test_a_path_out_of_the_allowed_folders_is_refused_and_so_is_a_control_character(tmp_path, monkeypatch):
    """The baseline is bind-mounted ``:ro`` into the container the checks run in (checks.py), so a text field on 设置
    cannot point it at any folder of this machine: it is resolved with realpath and kept inside the scenario folder,
    ~/workplace/vstatd-team or the app's data directory. A control character is refused in every path (a newline
    would be read back as a second line of a server's TOML, a NUL cannot be opened at all)."""
    svc, routes, server = scenario(tmp_path, monkeypatch)
    home = tmp_path / "home"
    (home / "workplace" / "vstatd-team").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))

    async def go():
        for patch, said in (({"baseline": "/etc/vstatd-baseline"}, "只读挂进"),
                            ({"baseline": "~/../../etc/passwd"}, "不能用 .."),
                            ({"baseline": "${sample}/../../etc"}, "不能用 .."),
                            ({"baseline": "/tmp/base\x00line"}, "不能用的字符"),
                            ({"server_configs": {"build": '/tmp/a.toml\nbench_runs = "/x"'}}, "不能用的字符"),
                            ({"docker": {"runner": "/usr/local/bin/doc\nker"}}, "不能用的字符"),
                            ({"docker": {"host": "tcp://bench.example:2375\nx"}}, "不能用的字符")):
            r = await post(routes, {"settings": patch})
            assert (r.status, r.code) == (400, "invalid_settings"), patch
            assert any(said in p for p in r.body["problems"]), (patch, r.body["problems"])
            assert not (svc.data_dir / "settings.json").exists(), patch
        # inside the scenario folder it holds, and so does the bench owner's folder and the app's data directory
        (svc.data_dir / "baseline").mkdir()
        for d in ("baseline-final", "baseline"):  # a baseline is an existing folder wherever it is
            (home / "workplace" / "vstatd-team" / d).mkdir(parents=True, exist_ok=True)
        for value in ("${sample}/bench/own-baseline", "~/workplace/vstatd-team/baseline-final",
                      str(home / "workplace" / "vstatd-team" / "baseline"), str(svc.data_dir / "baseline")):
            r = await post(routes, {"settings": {"baseline": value}})
            assert r.status == 200, (value, r.body)
            assert json.loads((svc.data_dir / "settings.json").read_text(encoding="utf-8"))["baseline"] == value

    asyncio.run(go())


def test_the_baseline_cannot_be_the_home_folder_a_dot_folder_or_a_link_out_of_the_scenario(tmp_path, monkeypatch):
    """From the review of #57: ``~`` would hand the checks' container (the agents' code, network access,
    ``seccomp=unconfined``) the AWS and SSH credentials. The home folder itself, a dot folder (also below an allowed
    root) and a symbolic link in the scenario folder that leads out are all refused, and nothing is written."""
    svc, routes, server = scenario(tmp_path, monkeypatch)
    home = tmp_path / "home"
    for d in (".aws", ".ssh", "workplace/vstatd-team/.ssh", "workplace/other"):
        (home / d).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "sample" / "bench" / "link-out").symlink_to(outside)
    (tmp_path / "sample" / "bench" / "link-ssh").symlink_to(home / ".ssh")

    async def go():
        for value in ("~", str(home), "~/", "~/.aws", "~/.ssh", "~/workplace/other",
                      "~/workplace/vstatd-team", "~/workplace/vstatd-team/.ssh", str(svc.data_dir),
                      "${sample}/bench/link-out", "${sample}/bench/link-out/baseline", "${sample}/bench/link-ssh"):
            r = await post(routes, {"settings": {"baseline": value}})
            assert (r.status, r.code) == (400, "invalid_settings"), value
            assert any("基线目录" in p for p in r.body["problems"]), (value, r.body["problems"])
            assert not (svc.data_dir / "settings.json").exists(), value
        # a saved file that names one of them is not used either: the run gets the team file's baseline
        settings_mod.save(svc.settings_file, {**settings_mod.defaults(json.loads(svc.team_file.read_text())),
                                              "baseline": "~/.aws"})
        team, _ = await asyncio.to_thread(svc._default_team)
        assert team["bench"]["baseline"] == str(tmp_path / "sample" / "bench" / "baseline")

    asyncio.run(go())


def test_a_root_that_is_a_link_to_the_home_folder_or_above_it_allows_nothing(tmp_path, monkeypatch):
    """From #64: with ~/workplace/vstatd-team a symbolic link to ~, the root resolved to the home folder and
    ~/Documents was accepted. A root that resolves to the home folder or above it is left out, the data directory's
    baseline/ folder too; the scenario folder still holds."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    (home / "workplace").mkdir()
    monkeypatch.setenv("HOME", str(home))
    team_dir = home / "workplace" / "vstatd-team"

    async def go():
        for target in (home, tmp_path):  # the home folder, and a folder above it
            team_dir.unlink(missing_ok=True)
            team_dir.symlink_to(target)
            (svc.data_dir / "baseline").unlink(missing_ok=True)
            (svc.data_dir / "baseline").symlink_to(target)
            for value in ("~/Documents", str(home / "Documents"), "~/workplace/vstatd-team/Documents",
                          str(svc.data_dir / "baseline"), str(svc.data_dir / "baseline" / "Documents")):
                r = await post(routes, {"settings": {"baseline": value}})
                assert (r.status, r.code) == (400, "invalid_settings"), (target, value)
                assert any("只读挂进" in p for p in r.body["problems"]), (value, r.body["problems"])
                assert not (svc.data_dir / "settings.json").exists(), value
        r = await post(routes, {"settings": {"baseline": "${sample}/bench/own-baseline"}})
        assert r.status == 200, r.body

    asyncio.run(go())


def test_a_root_that_is_a_link_into_a_dot_folder_or_another_users_home_allows_nothing(tmp_path, monkeypatch):
    """From the review of #67: a root linked to ~/.ssh had nothing below it starting with a dot, and one linked to
    another user's home is not above this one, so both still let a folder in. A root a link leads out of where it is
    written allows nothing. glayyiyi's review of #67 adds ~/.aws and a folder outside the home folder (as /etc)."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    home, other, etc = tmp_path / "home", tmp_path / "users" / "bob", tmp_path / "etc"
    targets = (home / ".ssh", home / ".aws", other, etc)
    for d in (home / "workplace", *(t / "sub" for t in targets)):
        d.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    team_dir, data_base = home / "workplace" / "vstatd-team", svc.data_dir / "baseline"

    async def go():
        for target in targets:
            for link in (team_dir, data_base):
                link.unlink(missing_ok=True)
                link.symlink_to(target)
            for value in ("~/workplace/vstatd-team/sub", str(data_base), str(data_base / "sub")):
                r = await post(routes, {"settings": {"baseline": value}})
                assert (r.status, r.code) == (400, "invalid_settings"), (target, value)
                assert any("只读挂进" in p for p in r.body["problems"]), (value, r.body["problems"])
                assert not (svc.data_dir / "settings.json").exists(), value

    asyncio.run(go())


def homes(tmp_path, monkeypatch, home_as=None):
    """alice's home (<tmp>/users/alice, $HOME, or *home_as* as a link to it) beside bob's, and a disk outside both;
    resolved first (on a Mac /var is /private/var). → (alice's home as $HOME writes it, bob's home, the disk)."""
    tmp = tmp_path.resolve()
    home, bob, disk = tmp / "users" / "alice", tmp / "users" / "bob", tmp / "disk"
    for d in (home, bob / "workplace", disk):
        d.mkdir(parents=True)
    if home_as is not None:
        home_as.parent.mkdir(parents=True, exist_ok=True)
        home_as.symlink_to(home)
        home = home_as
    monkeypatch.setenv("HOME", str(home))
    return home, bob, disk


def a_sample(folder: Path) -> Path:
    """A stand-in scenario folder at *folder* (it and its parents made). A baseline saved in 设置 is checked only
    when it differs from the team file's (``${sample}/bench/baseline``), so these tests save ``own-baseline``."""
    for d in ("checks", "reference-project", "bench/own-baseline"):
        (folder / d).mkdir(parents=True, exist_ok=True)
    return folder


def sample_at(svc, path: Path) -> None:
    """The scenario folder as setup.sh records it: *path*, as written."""
    (svc.data_dir / paths.SAMPLE_FILE).write_text(json.dumps({"sample": str(path)}), encoding="utf-8")


async def saved(routes, value):
    r = await post(routes, {"settings": {"baseline": value}})
    assert r.status == 200, (value, r.body)


async def refused(routes, svc, value, *said):
    r = await post(routes, {"settings": {"baseline": value}})
    assert (r.status, r.code) == (400, "invalid_settings"), value
    for s in ("只读挂进", *said):
        assert any(s in p for p in r.body["problems"]), (value, s, r.body["problems"])
    assert not (svc.data_dir / "settings.json").exists(), value


def test_a_link_above_a_root_is_followed_with_workplace_on_another_disk(tmp_path, monkeypatch):
    """From glayyiyi's review of #67: with ~/workplace a link to another disk, the team folder and a ${sample} below
    it allowed nothing, the baseline bench.py tells a bench owner to use included. A link above a root is followed."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    home, _, disk = homes(tmp_path, monkeypatch)
    (disk / "workplace" / "vstatd-team" / "baseline").mkdir(parents=True)
    a_sample(disk / "workplace" / "sample")
    (home / "workplace").symlink_to(disk / "workplace")
    sample_at(svc, home / "workplace" / "sample")

    async def go():
        for value in ("~/workplace/vstatd-team/baseline", "${sample}/bench/own-baseline"):
            await saved(routes, value)

    asyncio.run(go())


def test_a_link_above_a_root_is_followed_with_the_home_folder_itself_a_link(tmp_path, monkeypatch):
    """From glayyiyi's review of #67: $HOME itself a link (as /home -> /System/Volumes/Data/home) dropped both roots."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    home, _, _ = homes(tmp_path, monkeypatch, home_as=tmp_path.resolve() / "links" / "alice")
    (home / "workplace" / "vstatd-team" / "baseline").mkdir(parents=True)
    a_sample(home / "workplace" / "sample")
    sample_at(svc, home / "workplace" / "sample")

    async def go():
        for value in ("~/workplace/vstatd-team/baseline", "${sample}/bench/own-baseline"):
            await saved(routes, value)

    asyncio.run(go())


@pytest.mark.parametrize("how", ["sample.json", "VSTATD_SAMPLE"])
def test_a_link_above_a_root_is_followed_with_the_scenario_folder_set_through_a_link(tmp_path, monkeypatch, how):
    """From glayyiyi's review of #67: ${sample} set through a link allowed nothing, as setup.sh records it in
    sample.json and as VSTATD_SAMPLE gives it."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    _, _, disk = homes(tmp_path, monkeypatch)
    a_sample(disk / "src" / "sample")
    via = tmp_path.resolve() / "src-link"
    via.symlink_to(disk / "src")
    if how == "sample.json":
        sample_at(svc, via / "sample")
    else:
        (svc.data_dir / paths.SAMPLE_FILE).unlink()
        monkeypatch.setenv("VSTATD_SAMPLE", str(via / "sample"))

    async def go():
        await saved(routes, "${sample}/bench/own-baseline")

    asyncio.run(go())


WHY = {"dot": "它解析到以 . 开头的文件夹里", "beside": "它解析到家目录旁边的文件夹里（别人的家目录一类）",
       "home": "它是家目录或家目录的上级", "self-link": "它本身是链接"}
MOVED = [(where, how) for where in ("dot", "beside", "home") for how in (None, *SPELLINGS)] + [("self-link", None)]


@pytest.mark.parametrize("where,how", MOVED, ids=[f"{w}-{h or 'plain'}" for w, h in MOVED])
def test_a_root_a_link_moved_into_a_dot_folder_or_beside_the_home_folder_or_a_root_that_is_a_link_allows_nothing(
        tmp_path, monkeypatch, where, how):
    """The other side of following a link above a root: ~/workplace linked to ~/.ssh (dot) or to bob's workplace
    (beside) lets in neither the team folder nor a ${sample} below it; a ${sample} it moved onto the home folder
    (home) is refused, and the team folder itself a link stays refused. From the review of #71: the same holds with
    the link written in another spelling of the folder (upper case, the /System/Volumes/Data firmlink), which
    realpath keeps, so the home folder is found by stat. The reason names the root and says why."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    home, bob, disk = homes(tmp_path, monkeypatch)
    if not spelled_alike(home, how):
        pytest.skip(f"this machine does not reach a folder by its {how} spelling")
    workplace, team, sample = home / "workplace", "~/workplace/vstatd-team", "${sample}"
    if where == "self-link":
        (disk / "elsewhere" / "sub").mkdir(parents=True)
        (workplace / "vstatd-team").parent.mkdir()
        (workplace / "vstatd-team").symlink_to(disk / "elsewhere")
        cases = [("~/workplace/vstatd-team/sub", team)]
    elif where == "home":
        a_sample(home)
        sample_at(svc, workplace / home.name)  # ~/workplace/alice, with ~/workplace -> the folder above the home
        workplace.symlink_to(spelled(home.parent, how))
        cases = [("${sample}/bench/own-baseline", sample)]
    else:
        target = home / ".ssh" / "workplace" if where == "dot" else bob / "workplace"
        (target / "vstatd-team" / "sub").mkdir(parents=True)
        a_sample(target / "sample")
        sample_at(svc, workplace / "sample")
        workplace.symlink_to(spelled(target, how))
        cases = [("~/workplace/vstatd-team/sub", team), ("${sample}/bench/own-baseline", sample)]

    async def go():
        for value, root in cases:
            await refused(routes, svc, value, f"{root} 这次不能用：{WHY[where]}")

    asyncio.run(go())


@pytest.mark.parametrize("to", ["bob", "home-parent", None], ids=["bob-workplace", "home-parent", "plain"])
def test_beside_the_home_folder_counts_beside_home_as_written_when_home_is_a_link(tmp_path, monkeypatch, to):
    """From glayyiyi's review of #71: with $HOME a link (<tmp>/home/alice -> <tmp>/users/alice), "beside" was judged
    only beside the resolved home, so ~/workplace linked to bob's workplace beside $HOME as written
    (<tmp>/home/bob/workplace), or to <tmp>/home itself, let both roots in. Both are refused; with ~/workplace a plain
    folder both still hold."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    home, _, _ = homes(tmp_path, monkeypatch, home_as=tmp_path.resolve() / "home" / "alice")
    target = {"bob": home.parent / "bob" / "workplace", "home-parent": home.parent, None: home / "workplace"}[to]
    (target / "vstatd-team" / "sub").mkdir(parents=True)
    a_sample(target / "sample")
    sample_at(svc, home / "workplace" / "sample")
    if to:
        (home / "workplace").symlink_to(target)
    values = (("~/workplace/vstatd-team/sub", "~/workplace/vstatd-team"), ("${sample}/bench/own-baseline", "${sample}"))

    async def go():
        for value, root in values:
            if to:
                await refused(routes, svc, value, f"{root} 这次不能用：{WHY['beside']}")
            else:
                await saved(routes, value)

    asyncio.run(go())


def test_a_scenario_folder_written_beside_the_home_folder_holds_as_before(tmp_path, monkeypatch):
    """The two rules a link above a root brings are for a root such a link moved only. A ${sample} written where it
    is, beside the home folder (as /Users/Shared), holds as at 21532db."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    home, _, _ = homes(tmp_path, monkeypatch)
    sample_at(svc, a_sample(home.parent / "shared" / "sample"))

    async def go():
        await saved(routes, "${sample}/bench/own-baseline")

    asyncio.run(go())


def test_a_baseline_in_the_scenario_or_the_team_folder_must_be_an_existing_folder_too(tmp_path, monkeypatch):
    """From glayyiyi's review of #67: only the data directory's baseline/ had to be a folder, so a file or a missing
    path below ${sample}/ or the team folder was saved. Each is refused; an existing folder holds."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    home = tmp_path / "home"
    team_dir = home / "workplace" / "vstatd-team"
    team_dir.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    (tmp_path / "sample" / "bench" / "a-file").write_text("", encoding="utf-8")
    (team_dir / "a-file").write_text("", encoding="utf-8")

    async def go():
        for value in ("${sample}/bench/a-file", "${sample}/bench/not-there", "~/workplace/vstatd-team/a-file",
                      "~/workplace/vstatd-team/not-there"):
            r = await post(routes, {"settings": {"baseline": value}})
            assert (r.status, r.code) == (400, "invalid_settings"), value
            assert any("已有的文件夹" in p for p in r.body["problems"]), (value, r.body["problems"])
            assert not (svc.data_dir / "settings.json").exists(), value
        (team_dir / "own").mkdir()
        for value in ("${sample}/bench/own-baseline", "~/workplace/vstatd-team/own"):
            r = await post(routes, {"settings": {"baseline": value}})
            assert r.status == 200, (value, r.body)

    asyncio.run(go())


def test_only_the_baseline_folder_of_the_data_directory_holds_and_it_must_be_a_folder(tmp_path, monkeypatch):
    """From #64: the whole data directory was a root, so its runs/ and even sample.json were accepted. Only its
    baseline/ folder (or a folder below it) holds, and it must be a folder that is there."""
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    data = svc.data_dir
    (data / "runs" / "r1").mkdir(parents=True)

    async def go():
        for value in (data / "runs", data / "runs" / "r1", data / "sample.json", data / "baseline"):
            r = await post(routes, {"settings": {"baseline": str(value)}})
            assert (r.status, r.code) == (400, "invalid_settings"), value
            assert any("基线目录" in p for p in r.body["problems"]), (value, r.body["problems"])
        (data / "baseline").write_text("", encoding="utf-8")  # a file of that name is not a folder
        r = await post(routes, {"settings": {"baseline": str(data / "baseline")}})
        assert (r.status, r.code) == (400, "invalid_settings")
        assert any("已有的文件夹" in p for p in r.body["problems"]), r.body["problems"]
        (data / "baseline").unlink()
        (data / "baseline" / "own").mkdir(parents=True)
        assert not (data / "settings.json").exists()
        for value in (data / "baseline", data / "baseline" / "own"):
            r = await post(routes, {"settings": {"baseline": str(value)}})
            assert r.status == 200, (value, r.body)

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


def test_readiness_reads_the_settings_that_are_loaded_not_what_the_team_dict_gives_back(tmp_path, monkeypatch):
    """准备情况 and 设置 must read one source. Here the team file's ``servers.build`` has no ``--config`` of its own,
    so the setting cannot be written back into the team dict: anything that re-derived the settings from that dict
    would say the build server's configuration path is not filled in, while the page says what it really is."""
    svc, routes, server = scenario(tmp_path, monkeypatch)
    monkeypatch.setattr(svc.probes, "refresh", lambda *a, **k: None)  # no Docker or doctor.sh probe in this test
    seen: list[dict] = []
    real = settings_mod.release_inputs
    monkeypatch.setattr(settings_mod, "release_inputs", lambda s: seen.append(dict(s)) or real(s))

    async def go():
        conf = {"build": str(server / "build.toml"), "bench": str(server / "bench.toml")}
        r = await post(routes, {"settings": {"mode": "servers", "server_configs": conf,
                                             "docker": {"runner": "", "host": "tcp://bench.example:2375"}}})
        assert r.status == 200 and r.body["release"]["ok"] is False
        page, seen[:] = r.body["release"], []
        rd = await call(routes, "GET", "/readiness")
        item = {i["key"]: i for i in rd.body["items"]}["release_inputs"]
        assert rd.status == 200 and item["ok"] is False
        assert item["detail"] == page["detail"] + "；要粘的三行在「设置」页上"
        # what 准备情况 handed release_inputs is the settings as they were loaded, field for field — the same source
        # the page reads (_settings_view)
        got, _, _ = await asyncio.to_thread(svc._settings)
        assert seen == [got]
        # the team dict cannot give every field back, so re-deriving the settings from it drops the Docker host
        team, _ = await asyncio.to_thread(svc._default_team)
        assert settings_mod.defaults(team)["docker"] == {"runner": "", "host": ""} != got["docker"]

    asyncio.run(go())


def test_the_lines_to_paste_keep_the_home_folder_written_out(tmp_path, monkeypatch):
    """Every other string of a reply writes the home folder ``~`` (display.py), but the build server takes absolute
    paths only and expands no ``~`` (mcp/build/buildserver/core.py), so the three lines keep it written out."""
    svc, routes, server = scenario(tmp_path, monkeypatch)
    home = tmp_path / "home"
    (home / "bench-state").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    # the bench server writes its own state folder with a ~, and the build server's file sits in the home folder
    (home / "build.toml").write_text(BUILD_TOML.format(root=tmp_path), encoding="utf-8")
    (server / "bench.toml").write_text(
        BENCH_TOML.format(root=tmp_path).replace(f'state = "{tmp_path}/server/bench-state"', 'state = "~/bench-state"')
        .replace(f'baseline = "{tmp_path}/server/baseline"', f'baseline = "{home}/baseline"'), encoding="utf-8")

    async def go():
        conf = {"build": str(home / "build.toml"), "bench": str(server / "bench.toml")}
        r = await post(routes, {"settings": {"mode": "servers", "server_configs": conf}})
        assert r.status == 200
        lines = r.body["release"]["paste_lines"]
        assert lines == [f'bench_results = "{home}/bench-state/results"', f'bench_runs = "{home}/bench-state/runs"',
                         f'bench_baseline = "{home}/baseline"']
        assert all(Path(ln.split('"')[1]).is_absolute() and "~" not in ln for ln in lines)
        # every other string of the same reply still writes the home folder as ~
        assert r.body["release"]["config"] == "~/build.toml"
        assert r.body["settings"]["server_configs"]["build"] == "~/build.toml"

    asyncio.run(go())


def test_defaults_apply_and_check_stand_on_their_own():
    """settings.py without the service: the team file's defaults, a value sent back unchanged, and apply()."""
    team = json.loads(constants.TEAM_FILE.read_text(encoding="utf-8"))
    dflt = settings_mod.defaults(team)
    # a field sent back exactly as the team file has it is that default, ${sample} and all
    got, probs = settings_mod.check(dict(dflt), team)
    assert (got, probs) == (dflt, [])
    # apply() changes the team dict only, never the file, and leaves a server command line's other words alone
    changed = {**dflt, "mode": "servers", "docker": {"runner": "", "host": "unix:///tmp/d.sock"}}
    out = settings_mod.apply(team, changed)
    assert team["connectors"] == "direct" and out["connectors"] == "servers"
    assert out["check_runner"]["docker"][:3] == ["docker", "-H", "unix:///tmp/d.sock"]
    assert out["servers"]["build"][-2:] == team["servers"]["build"][-2:]
    twice = settings_mod.apply(settings_mod.apply(team, changed), changed)  # applied again: one -H, not two
    assert twice["check_runner"]["docker"].count("-H") == 1


# --- #64: follow-ups from the review of #57 ---------------------------------------------------------------------- #

def test_a_stored_setting_that_no_longer_holds_up_is_said_on_the_page_not_dropped_silently(tmp_path, monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    outside = tmp_path / "elsewhere" / "baseline"  # not below ${sample}/, ~/workplace/vstatd-team/ or the data dir
    outside.mkdir(parents=True)

    async def go():
        r = await call(routes, "GET", "/settings")
        assert r.status == 200 and r.body["dropped"] == []  # no file: nothing was saved, nothing dropped
        # a file saved by an older version, or before the folder rules were what they are now
        (svc.data_dir / "settings.json").write_text(json.dumps({"baseline": str(outside), "board_decides": True}),
                                                    encoding="utf-8")
        r = await call(routes, "GET", "/settings")
        assert r.body["settings"]["baseline"] == r.body["defaults"]["baseline"]  # the team file's value is used
        assert r.body["settings"]["board_decides"] is True  # what still holds is kept
        [said] = r.body["dropped"]
        assert "「基线目录」" in said
        # a file that is not JSON at all is said too
        (svc.data_dir / "settings.json").write_text("{ not json", encoding="utf-8")
        r = await call(routes, "GET", "/settings")
        assert r.body["settings"] == r.body["defaults"] and len(r.body["dropped"]) == 1
        assert "settings.json 读不了" in r.body["dropped"][0]
        # a save stores what holds up today: nothing is dropped any more
        r = await post(routes, {"settings": {"board_decides": True}})
        assert r.status == 200 and r.body["dropped"] == []
        assert (await call(routes, "GET", "/settings")).body["dropped"] == []

    asyncio.run(go())


def test_settings_json_keeps_only_the_fields_that_differ_from_the_team_file(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)
    file = svc.data_dir / "settings.json"

    async def go():
        dflt = (await call(routes, "GET", "/settings")).body["defaults"]
        r = await post(routes, {"settings": {**dflt, "board_decides": True}})  # the page sends every field back
        assert r.status == 200 and r.body["settings"] == {**dflt, "board_decides": True}
        kept = {"board_decides": True, "docker": {"runner": "", "host": ""}}  # stored every time (the next test)
        assert json.loads(file.read_text(encoding="utf-8")) == kept
        build = str(server / "build.toml")
        r = await post(routes, {"settings": {"mode": "servers", "server_configs": {**dflt["server_configs"],
                                                                                   "build": build}}})
        assert r.status == 200
        assert json.loads(file.read_text(encoding="utf-8")) == {
            "mode": "servers", "server_configs": {"build": build}, **kept, "board_decides": False}
        # a file stored whole by the version before this one is still read as it was
        file.write_text(json.dumps({**dflt, "board_decides": True}), encoding="utf-8")
        got = (await call(routes, "GET", "/settings")).body
        assert got["settings"] == {**dflt, "board_decides": True} and got["dropped"] == []
        # a default the team file changes later is followed, as it is not pinned in settings.json
        file.write_text(json.dumps({"mode": "servers", "server_configs": {"build": build}}), encoding="utf-8")
        team = json.loads(svc.team_file.read_text(encoding="utf-8"))
        team["bench"]["baseline"] = "${sample}/bench/new-baseline"
        svc.team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")
        got = (await call(routes, "GET", "/settings")).body
        assert got["settings"]["baseline"] == "${sample}/bench/new-baseline" and got["dropped"] == []
        assert got["settings"]["mode"] == "servers" and got["settings"]["server_configs"]["build"] == shown(build)

    asyncio.run(go())


def test_the_security_switches_saved_equal_to_the_default_stay_as_saved_when_the_default_changes(tmp_path,
                                                                                               monkeypatch):
    svc, routes, _ = scenario(tmp_path, monkeypatch)
    real = settings_mod.defaults

    async def go():
        dflt = (await call(routes, "GET", "/settings")).body["defaults"]
        assert dflt["board_decides"] is False and dflt["docker"] == {"runner": "", "host": ""}
        assert (await post(routes, {"settings": dflt})).status == 200  # saved as the defaults are
        # a team file that later turns board_decides on does not turn it on for the owner who saved it off
        team = json.loads(svc.team_file.read_text(encoding="utf-8"))
        team["servers"]["board_decides"] = True
        svc.team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")
        # nor does a version whose Docker defaults are another runner and a remote host
        runner = executable(tmp_path / "bin" / "other-docker")
        monkeypatch.setattr(settings_mod, "defaults",
                            lambda t: {**real(t), "docker": {"runner": runner, "host": "tcp://alice-box:2375"}})
        got = (await call(routes, "GET", "/settings")).body
        assert got["defaults"]["board_decides"] is True and got["defaults"]["docker"]["host"] == "tcp://alice-box:2375"
        assert got["settings"]["board_decides"] is False
        assert got["settings"]["docker"] == {"runner": "", "host": ""} and got["dropped"] == []
        stored = json.loads((svc.data_dir / "settings.json").read_text(encoding="utf-8"))
        assert stored == {"board_decides": False, "docker": {"runner": "", "host": ""}}

    asyncio.run(go())


def test_a_server_configuration_file_must_be_a_toml_file(tmp_path, monkeypatch):
    svc, routes, server = scenario(tmp_path, monkeypatch)

    async def go():
        for name in ("build.conf", "build.toml.bak", "build"):
            r = await post(routes, {"settings": {"server_configs": {"build": str(server / name)}}})
            assert (r.status, r.code) == (400, "invalid_settings"), name
            assert r.body["problems"] == ["「build 服务器的配置文件」要是 .toml 文件"], name
            assert not (svc.data_dir / "settings.json").exists(), name
        r = await post(routes, {"settings": {"server_configs": {"bench": "~/elsewhere/bench.toml"}}})
        assert r.status == 200 and r.body["settings"]["server_configs"]["bench"] == "~/elsewhere/bench.toml"

    asyncio.run(go())
