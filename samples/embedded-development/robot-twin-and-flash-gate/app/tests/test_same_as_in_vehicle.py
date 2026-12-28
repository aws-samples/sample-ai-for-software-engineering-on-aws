"""The files this app keeps as the in-vehicle app has them (D2, "As is"): each is the in-vehicle file with the name
map applied, line for line. When the in-vehicle app changes one of them, this test names the file; copy it over,
apply the map, and run this app's tests. A file that needs another difference is no longer "as is": move it to
"Change" in docs/kiro-crew-app.md D2 in the same change. The in-vehicle app is never changed to suit this one (D1).

Both ways (#83 review, S6): every file in AS_IS is the in-vehicle file, and every file of this app that is the in-vehicle
file at the same path is in AS_IS. Skips, saying so, when the in-vehicle scenario is not in the checkout.
"""

from __future__ import annotations

import difflib
import os
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]
IV_APP = APP.parents[1] / "in-vehicle-dev-server" / "app"  # read by its path relative to this app

# The in-vehicle name -> this app's, applied to the in-vehicle text in this order (D1, D2).
NAME_MAP = (
    ("team-vstatd.json", "team-rb1.json"),
    # the private module namespace both apps' bootstrap imports through: one name per app, or two apps in one
    # gateway would load each other's code (not in D2's map; found while copying)
    ("_vstatdteam_backend", "_rb1team_backend"),
    ("vstatd-team", "rb1-team"),
    ("VSTATD_", "RB1_"),
    ("AIDLC-Embedded团队", "AIDLC-Robot团队"),
    ("the vstatd team", "the rb1 team"),
)

AS_IS = (
    "backend/routes.py",
    "backend/hooks.py",
    "backend/team/__init__.py",
    "backend/team/gateway.py",
    "backend/team/httpkit.py",
    "backend/team/store.py",
    "backend/team/toollog.py",
    "backend/team/outputs.py",
    "backend/team/roster.py",
    "backend/team/delivery.py",
    "backend/team/sessions.py",
    "backend/team/gitwork.py",
    "backend/team/resultfiles.py",
    "backend/team/mcpclient.py",
    "backend/team/paths.py",
    "backend/team/flow.py",
    "backend/__init__.py",
    "backend/team/constants.py",  # D2 has it as Change: with the name map it is the in-vehicle file line for line
    "scripts/dev-install.sh",
    "scripts/kcapi.sh",
    # the IV tests of as-is modules, copied as is (D2)
    "tests/test_gateway.py",
    "tests/test_gitwork.py",
    "tests/test_mcpclient.py",
    "tests/test_sessions.py",
    "tests/http_fakes.py",
    "tests/conftest.py",
    # the IV tests and fixtures of the copied flow and board, identical too (#83 review S6: the list is exact)
    "tests/teamkit.py",
    "tests/test_board.py",
    "tests/test_flow.py",
    "tests/test_gate_talk.py",
    "tests/test_outputs.py",
    "tests/test_phases.py",
    "tests/test_retry.py",
    "tests/test_service.py",
    "tests/test_skeleton.py",
    "tests/test_steady.py",
    "tests/test_takeover.py",
    "tests/test_team.py",
    "tests/fixtures/task_template.md",
    "tests/fixtures/team.json",
    "tests/fixtures/target-template/.gitignore",
    "tests/fixtures/target-template/README.md",
    "tests/fixtures/target-template/package.json",
    "tests/fixtures/target-template/backend/.gitkeep",
    "tests/fixtures/target-template/contracts/.gitkeep",
    "tests/fixtures/target-template/docs/architecture/.gitkeep",
    "tests/fixtures/target-template/docs/design/.gitkeep",
    "tests/fixtures/target-template/docs/product/.gitkeep",
    "tests/fixtures/target-template/frontend/.gitkeep",
    "tests/fixtures/target-template/ops/.gitkeep",
    "tests/fixtures/target-template/tests/.gitkeep",
    ".gitignore",
    # UI files with none of the in-vehicle flow's words (D2)
    "ui/src/nav.ts",
    "ui/src/board/division.ts",
    "ui/src/board/hooks.ts",
    "ui/src/board/engine.ts",
    "ui/src/board/overlay.ts",
    "ui/src/board/diff.ts",
    "ui/src/board/Conveyor.tsx",
    "ui/src/board/Folder.tsx",
    "ui/src/board/EventFeed.tsx",
    "ui/src/board/RoleIcon.tsx",
    "ui/src/i18n/index.ts",
    "ui/src/test/stubs/app-sdk-ui.tsx",
    "ui/src/test/stubs/app-sdk.tsx",
    "ui/types/kirocrew-app-sdk.d.ts",
    # the rest of the UI that is the in-vehicle app's line for line, its tests and its build files (S6)
    "ui/src/AppBar.tsx",
    "ui/src/api.ts",
    "ui/src/kit.ts",
    "ui/src/board/Audit.tsx",
    "ui/src/board/DivisionGrid.tsx",
    "ui/src/board/Lanes.tsx",
    "ui/src/board/NodeCard.tsx",
    "ui/src/board/Outputs.tsx",
    "ui/src/board/Replay.tsx",
    "ui/src/board/ReviewRedo.tsx",
    "ui/src/board/SignOff.tsx",
    "ui/src/board/TeamGraph.tsx",
    "ui/src/board/format.ts",
    "ui/src/board/layout.ts",
    "ui/src/board/styles.ts",
    "ui/src/board/useBoard.ts",
    "ui/src/i18n/events.ts",
    "ui/src/item/ItemView.tsx",
    "ui/src/board/diff.test.ts",
    "ui/src/board/engine.test.ts",
    "ui/src/board/folder.test.tsx",
    "ui/src/board/format.test.ts",
    "ui/src/board/gate.test.tsx",
    "ui/src/board/lanes.test.ts",
    "ui/src/board/layout.test.ts",
    "ui/src/board/outputs.test.tsx",
    "ui/src/board/phases.test.tsx",
    "ui/src/board/retry.test.tsx",
    "ui/src/board/v3.test.tsx",
    "ui/src/test/setup.ts",
    "ui/src/test/stubs/lucide.tsx",
    "ui/src/test/fixtures/replay-im.json",
    "ui/preview/index.html",
    "ui/.gitignore",
    "ui/tsconfig.json",
    "ui/vite.config.ts",
    "ui/vite.preview.config.ts",
    "ui/vitest.config.ts",
)
# Not walked for the other direction: what a build or a test run leaves (none of it is in git).
NOT_SOURCES = {"node_modules", "dist", "__pycache__", ".pytest_cache", ".vite", "coverage"}


def mapped(text: str) -> str:
    for old, new in NAME_MAP:
        text = text.replace(old, new)
    return text


def test_the_as_is_files_are_the_in_vehicle_apps_own():
    if not IV_APP.is_dir():
        pytest.skip(f"the in-vehicle app is not in this checkout ({IV_APP}); nothing to compare")
    differing = []
    for rel in AS_IS:
        ours, theirs = APP / rel, IV_APP / rel
        assert theirs.is_file(), f"{rel}: the in-vehicle app has no such file any more; take it out of AS_IS (D2)"
        assert ours.is_file(), f"{rel}: missing here; cp {theirs} {ours} and apply NAME_MAP"
        want = mapped(theirs.read_text(encoding="utf-8")).splitlines()
        got = ours.read_text(encoding="utf-8").splitlines()
        if got != want:
            diff = "\n".join(list(difflib.unified_diff(want, got, f"in-vehicle {rel} (mapped)", f"robot {rel}",
                                                       lineterm="", n=0))[:12])
            differing.append(f"{rel}:\n{diff}\n  fix: cp {theirs} {ours}, then apply NAME_MAP "
                             f"({', '.join(f'{a} -> {b}' for a, b in NAME_MAP)})")
    assert not differing, "these files are no longer the in-vehicle app's:\n" + "\n".join(differing)


def test_every_file_that_is_the_in_vehicle_apps_own_is_listed_as_is():
    """S6: the other direction. A file at the same path as an in-vehicle file and the same after the name map is a copy
    nothing would keep in step: list it in AS_IS (and D2), or make it this app's own."""
    if not IV_APP.is_dir():
        pytest.skip(f"the in-vehicle app is not in this checkout ({IV_APP}); nothing to compare")
    unlisted = []
    for folder, dirs, names in os.walk(APP):
        dirs[:] = sorted(d for d in dirs if d not in NOT_SOURCES)
        for name in sorted(names):
            ours = Path(folder) / name
            rel = ours.relative_to(APP).as_posix()
            theirs = IV_APP / rel
            if rel in AS_IS or not theirs.is_file():
                continue
            a, b = ours.read_bytes(), theirs.read_bytes()
            try:
                same = a == b or a.decode("utf-8").splitlines() == mapped(b.decode("utf-8")).splitlines()
            except UnicodeDecodeError:
                same = False
            if same:
                unlisted.append(rel)
    assert not unlisted, "the same as the in-vehicle app's, but not in AS_IS:\n" + "\n".join(unlisted)


def test_the_name_map_leaves_no_in_vehicle_name_in_the_as_is_files():
    if not IV_APP.is_dir():
        pytest.skip(f"the in-vehicle app is not in this checkout ({IV_APP}); nothing to compare")
    for rel in AS_IS:
        text = (APP / rel).read_text(encoding="utf-8")
        for old, _ in NAME_MAP:
            assert old not in text, f"{rel} still says {old}"
