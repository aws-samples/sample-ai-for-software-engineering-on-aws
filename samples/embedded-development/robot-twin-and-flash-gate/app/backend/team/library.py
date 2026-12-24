"""知识库 on the home page and the board: the scenario's knowledge documents the team uses (``knowledge/`` only, never
``rehearsal/``, D9), with figures read from the files at request time, and one of them as text for the read-only
viewer. Read only; nothing here writes. This scenario has no findings backlog (D2)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from .httpkit import AppError

MAX_TEXT = 1_000_000  # bytes the viewer gets of one file
CITE_KEYS = ("RB1-NOTES", "TR", "REQ-RB1-007", "HL")
_SUBSECTION = re.compile(r"(?:^#+ |\*\*)§(\d+\.\d+)(?![.\d])", re.M)


def _sections(text: str) -> list[dict[str, Any]]:
    return [{"label": "节", "n": len(set(_SUBSECTION.findall(text)))}]


def _spec(text: str) -> list[dict[str, Any]]:
    return _sections(text) + [{"label": "页", "n": text.count("<!-- pagebreak -->") + 1}]


def _facts(text: str) -> list[dict[str, Any]]:
    return [{"label": "条目", "n": len(re.findall(r"^- id: \S+$", text, re.M))}]


def _criteria(text: str) -> list[dict[str, Any]]:
    return [{"label": "验收条件", "n": len(re.findall(r"^\| AC-\d+ \|", text, re.M))}]


def _hazards(text: str) -> list[dict[str, Any]]:
    return [{"label": "危害", "n": len(set(re.findall(r"^\| (HL-\d+) \|", text, re.M)))}]


def _test_points(text: str) -> list[dict[str, Any]]:
    # the points are written in flow style, ``- {id: PT-01, …}`` and ``- {id: DT-01, …}``, as knowledge/tests/ has them
    return [{"label": "测试点", "n": len(re.findall(r"^\s*-\s*\{?\s*id:\s*(?:PT|DT)-\d+", text, re.M))}]


# path, title, citation key, what it is, how its figures are counted (None: not a text file)
DOCS: tuple[tuple[str, str, str | None, str, Callable[[str], list[dict[str, Any]]] | None], ...] = (
    ("rb1-robot-notes.md", "RB-1 机器人说明", "RB1-NOTES", "机械、电机和 IMU、控制器固件、串口、flash 布局和镜像、安全条件、证据等级；引用要写页码", _spec),
    ("rb1-robot-notes.pdf", "RB-1 机器人说明（PDF）", None, "上面那份说明的排版版本，分页相同；这里只看 Markdown 版", None),
    ("team-rules.md", "团队规则", "TR", "固件规则、两套构建、资源限额、需求和冻结的测试、有界的修复、物理动作、完成的定义", _sections),
    ("requirement.md", "变更请求 REQ-RB1-007", "REQ-RB1-007", "执行器保护里的恢复限制和它的验收条件", _criteria),
    ("hazard-log.md", "危害记录", "HL", "固件改动的危害，每条的措施和验证它的检查或关卡", _hazards),
    ("tests/push-tests.yaml", "推测试", None, "冻结的推测试：测试点、种子、通过阈值，每个阈值引一个事实条目", _test_points),
    ("tests/drive-tests.yaml", "行驶测试", None, "AC-8、AC-9 的行驶测试：测试点、种子、通过阈值，每个阈值引一个事实条目", _test_points),
    ("facts/parameters.yaml", "事实条目 · 参数", None, "从说明和需求里摘出的参数，带页和节", _facts),
    ("facts/rules.yaml", "事实条目 · 规则和限值", None, "从说明和需求里摘出的规则和限值，带页和节", _facts),
)
TEXT_FILES = {p for p, *_, count in DOCS if count is not None}
BINARY_FILES = {p for p, *_, count in DOCS if count is None}
TITLES = {key: title for _, title, key, *_ in DOCS if key}
PATHS = {key: path for path, _, key, *_ in DOCS if key}


def docs(knowledge: Path) -> list[dict[str, Any]]:
    """KnowledgeDoc: every document, its figures counted from the file now (none when it is missing)."""
    out = []
    for path, title, key, desc, count in DOCS:
        f = Path(knowledge) / path
        present = f.is_file()
        counts: list[dict[str, Any]] = []
        if present and count is not None:
            try:
                counts = count(f.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                present = False
        out.append({"path": path, "title": title, "key": key, "desc": desc, "counts": counts, "present": present,
                    "text": count is not None, "rendered_from": "rb1-robot-notes.md" if path.endswith(".pdf") else None})
    return out


def read_text(knowledge: Path, rel: Any) -> dict[str, Any]:
    """One listed document as text, for the viewer: a relative path that stays inside *knowledge*, no PDF, <= 1 MB."""
    if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel:
        raise AppError("path 要写知识库里的文件（相对路径）", "invalid_path")
    parts = Path(rel).parts
    if Path(rel).is_absolute() or ".." in parts:
        raise AppError("path 只能是知识库文件夹里的相对路径", "invalid_path")
    if rel in BINARY_FILES:
        raise AppError(f"{rel} 是二进制文件（PDF），这里只能看文字：看 rb1-robot-notes.md，页码相同", "binary_file", 415)
    if rel not in TEXT_FILES:
        raise AppError(f"{rel} 不是团队用的知识库文档", "not_found", 404)
    root = Path(knowledge).resolve()
    f = (root / rel).resolve()
    if not f.is_relative_to(root):
        raise AppError(f"{rel} 指到了知识库文件夹外面", "invalid_path")
    if not f.is_file():
        raise AppError(f"知识库里没有 {rel}", "not_found", 404)
    if f.stat().st_size > MAX_TEXT:
        raise AppError(f"{rel} 太大了（超过 {MAX_TEXT // 1_000_000} MB）", "too_large", 413)
    data = f.read_bytes()
    if b"\x00" in data:
        raise AppError(f"{rel} 不是文字文件", "binary_file", 415)
    title = next(t for p, t, *_ in DOCS if p == rel)
    return {"path": rel, "title": title, "text": data.decode("utf-8", errors="replace"), "size": len(data)}


def cites(texts: list[str]) -> dict[str, int]:
    """How often each citation key is cited in *texts*: ``[RB1-NOTES``, ``[TR`` open a citation; ``REQ-RB1-007`` and
    ``HL-<n>`` are cited bare (knowledge/README.md)."""
    joined = "\n".join(texts)
    out = {k: len(re.findall(rf"\[{re.escape(k)}(?![\w-])", joined)) for k in ("RB1-NOTES", "TR")}
    out["REQ-RB1-007"] = len(re.findall(r"REQ-RB1-007(?!\d)", joined))
    out["HL"] = len(re.findall(r"(?<![\w-])HL-\d+", joined))
    return out
