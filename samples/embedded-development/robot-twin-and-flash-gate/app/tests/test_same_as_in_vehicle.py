"""The files this app keeps as the in-vehicle app has them (D2, "As is"): each is the in-vehicle file with the name
map applied, line for line. When the in-vehicle app changes one of them, this test names the file; copy it over,
apply the map, and run this app's tests. A file that needs another difference is no longer "as is": move it to
"Change" in docs/kiro-crew-app.md D2 in the same change. The in-vehicle app is never changed to suit this one (D1).

Skips, saying so, when the in-vehicle scenario is not in the checkout.
"""

from __future__ import annotations

import difflib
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
    "backend/team/mcpclient.py",
    "backend/team/paths.py",
    "backend/team/flow.py",
    "scripts/dev-install.sh",
    "scripts/kcapi.sh",
    # the IV tests of as-is modules, copied as is (D2)
    "tests/test_gateway.py",
    "tests/test_gitwork.py",
    "tests/test_mcpclient.py",
    "tests/test_sessions.py",
    "tests/http_fakes.py",
    "tests/conftest.py",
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
)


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


def test_the_name_map_leaves_no_in_vehicle_name_in_the_as_is_files():
    if not IV_APP.is_dir():
        pytest.skip(f"the in-vehicle app is not in this checkout ({IV_APP}); nothing to compare")
    for rel in AS_IS:
        text = (APP / rel).read_text(encoding="utf-8")
        for old, _ in NAME_MAP:
            assert old not in text, f"{rel} still says {old}"
