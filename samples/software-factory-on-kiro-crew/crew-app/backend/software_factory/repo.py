"""The example repository and the engine's git work.

The agents never see a ``.git`` folder. The engine exports a plain copy of the code into an agent's
work folder, and after the agent finishes it copies the changed files back into a clone the engine
owns and commits them there itself. Every git call runs with repository hooks turned off. This keeps
a model-written file from becoming a git hook or a git config entry that the engine would then run.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

GIT_IDENTITY = ("-c", "user.name=Software Factory", "-c", "user.email=software-factory@example.invalid")
SAFE = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "commit.gpgsign=false")
MAX_FILES = 500
MAX_FILE_BYTES = 1_000_000
MAX_DIFF_CHARS = 60_000


class RepoError(RuntimeError):
    pass


def _git_bin() -> str:
    found = shutil.which("git")
    if not found:
        raise RepoError("git is not installed")
    return found


def git(cwd: Path, *args: str, check: bool = True) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    proc = subprocess.run(
        [_git_bin(), *SAFE, *GIT_IDENTITY, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if check and proc.returncode != 0:
        raise RepoError(f"git {args[0]} failed: {proc.stderr.strip()[:500]}")
    return proc.stdout


def ensure_repo(repo_dir: Path, seed_dir: Path) -> None:
    """Create the example repository from the app's seed files, once."""
    if (repo_dir / ".git").is_dir():
        return
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    shutil.copytree(seed_dir, repo_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    git(repo_dir, "init", "-q", "-b", "main")
    git(repo_dir, "add", "-A")
    git(repo_dir, "commit", "-q", "-m", "AnyCompany storefront: initial code")


def clone_for_run(repo_dir: Path, engine_dir: Path, branch: str) -> None:
    git(repo_dir.parent, "clone", "-q", "--no-local", str(repo_dir), str(engine_dir))
    git(engine_dir, "checkout", "-q", "-b", branch)


def export_tree(engine_dir: Path, ref: str, dest: Path) -> None:
    """A plain copy of *ref* (no .git), through ``git archive`` and a filtered tar extract."""
    data = subprocess.run(
        [_git_bin(), *SAFE, "archive", "--format=tar", ref],
        cwd=engine_dir,
        capture_output=True,
        timeout=120,
        check=True,
    ).stdout
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="data")


def _regular_files(root: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__") and not os.path.islink(os.path.join(dirpath, d))]
        for name in filenames:
            p = Path(dirpath) / name
            if p.is_symlink() or not p.is_file() or name.endswith(".pyc"):
                continue
            out[p.relative_to(root).as_posix()] = p
    return out


def collect_changes(agent_copy: Path, engine_dir: Path, message: str) -> bool:
    """Copy the agent's files into the engine clone and commit them. True when something changed."""
    theirs = _regular_files(agent_copy)
    if len(theirs) > MAX_FILES:
        raise RepoError(f"the agent's copy has more than {MAX_FILES} files")
    ours = _regular_files(engine_dir)
    for rel, src in theirs.items():
        if src.stat().st_size > MAX_FILE_BYTES:
            raise RepoError(f"{rel} is larger than {MAX_FILE_BYTES} bytes")
        dst = engine_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    for rel, path in ours.items():
        if rel not in theirs:
            path.unlink()
    git(engine_dir, "add", "-A")
    if not git(engine_dir, "status", "--porcelain").strip():
        return False
    git(engine_dir, "commit", "-q", "-m", message)
    return True


def diff(engine_dir: Path, base: str = "origin/main") -> str:
    text = git(engine_dir, "diff", f"{base}...HEAD")
    if len(text) > MAX_DIFF_CHARS:
        text = text[:MAX_DIFF_CHARS] + "\n[diff cut at 60000 characters]\n"
    return text


def prepare_check(engine_dir: Path, check_dir: Path, acceptance_tests: list[Path]) -> None:
    """A fresh checkout of the run branch, with the tests from main restored and the task's acceptance tests added."""
    if check_dir.exists():
        shutil.rmtree(check_dir)
    export_tree(engine_dir, "HEAD", check_dir)
    base_tests = check_dir.parent / (check_dir.name + "-base")
    if base_tests.exists():
        shutil.rmtree(base_tests)
    export_tree(engine_dir, "origin/main", base_tests)
    for rel, src in _regular_files(base_tests / "tests").items() if (base_tests / "tests").is_dir() else []:
        dst = check_dir / "tests" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    shutil.rmtree(base_tests)
    for t in acceptance_tests:
        shutil.copyfile(t, check_dir / "tests" / t.name)


def release(repo_dir: Path, engine_dir: Path, branch: str, tag: str, message: str) -> str:
    git(repo_dir, "fetch", "-q", str(engine_dir), f"{branch}:{branch}")
    git(repo_dir, "merge", "-q", "--no-ff", branch, "-m", message)
    git(repo_dir, "tag", tag)
    return git(repo_dir, "rev-parse", "--short", "HEAD").strip()
