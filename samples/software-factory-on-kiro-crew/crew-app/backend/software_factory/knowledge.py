"""Line knowledge: one Markdown file per entry, with a YAML header.

Entries live in the app's data folder under ``knowledge/<status>/<ID>.md``. ``knowledge/approved`` is
listed in app.json ``agentReadOnlyDirs``: agents read it and never write it, and only this module
moves an entry there, after a person in the domain expert role approves it.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .store import now_iso, write_text

STATUSES = ("proposed", "approved", "retired")
_ID_RE = re.compile(r"^[A-Z]{2,5}-\d{3}$")
_HEADER_RE = re.compile(r"^---\n(.*?)\n---\n?(.*)$", re.S)

#: Header fields a proposed entry must carry before a person sees it.
PROPOSAL_FIELDS = ("title", "applies_to", "source_correction")


@dataclass
class Entry:
    meta: dict[str, Any]
    body: str

    @property
    def id(self) -> str:
        return str(self.meta.get("id", ""))

    def to_api(self) -> dict[str, Any]:
        return {**self.meta, "rule": self.body.strip()}


def id_prefix(line_id: str) -> str:
    """``anycompany-storefront`` -> ``STO``. TODO(@xg-gh-25): the entry ID format."""
    last = line_id.split("-")[-1] or line_id
    return re.sub(r"[^A-Za-z]", "", last)[:3].upper() or "KNO"


def parse(text: str) -> Entry:
    m = _HEADER_RE.match(text.replace("\r\n", "\n"))
    if not m:
        raise ValueError("the entry has no YAML header between --- lines")
    meta = yaml.safe_load(m.group(1)) or {}
    if not isinstance(meta, dict):
        raise ValueError("the entry header is not a mapping")
    return Entry(meta, m.group(2))


def render(entry: Entry) -> str:
    header = yaml.safe_dump(entry.meta, sort_keys=False, allow_unicode=True).strip()
    return f"---\n{header}\n---\n\n{entry.body.strip()}\n"


def check_proposal(entry: Entry) -> list[str]:
    """What is wrong with a proposal, as a list of problems (empty when it is usable)."""
    problems = [f"missing {f}" for f in PROPOSAL_FIELDS if not entry.meta.get(f)]
    applies = entry.meta.get("applies_to")
    if applies is not None and not isinstance(applies, list):
        problems.append("applies_to is not a list")
    if len(entry.body.strip()) < 20:
        problems.append("the rule text is missing or too short")
    if len(entry.body) > 4000:
        problems.append("the rule text is longer than 4000 characters")
    return problems


class KnowledgeBase:
    def __init__(self, root: Path) -> None:
        self.root = root

    def ensure(self, seed_dir: Path | None = None) -> None:
        for s in STATUSES:
            (self.root / s).mkdir(parents=True, exist_ok=True)
        if seed_dir and seed_dir.is_dir() and not any((self.root / "approved").glob("*.md")):
            for src in sorted(seed_dir.glob("*.md")):
                shutil.copyfile(src, self.root / "approved" / src.name)

    def list(self, status: str) -> list[Entry]:
        out = []
        for path in sorted((self.root / status).glob("*.md")):
            try:
                out.append(parse(path.read_text(encoding="utf-8")))
            except (ValueError, yaml.YAMLError):
                continue
        return out

    def approved_for(self, line_id: str) -> list[Entry]:
        return [e for e in self.list("approved") if line_id in (e.meta.get("applies_to") or [])]

    def find(self, entry_id: str) -> tuple[str, Entry] | None:
        if not _ID_RE.match(entry_id):
            return None
        for s in STATUSES:
            path = self.root / s / f"{entry_id}.md"
            if path.is_file():
                return s, parse(path.read_text(encoding="utf-8"))
        return None

    def next_id(self, prefix: str) -> str:
        nums = [
            int(p.stem.split("-")[1])
            for s in STATUSES
            for p in (self.root / s).glob(f"{prefix}-*.md")
            if _ID_RE.match(p.stem)
        ]
        return f"{prefix}-{(max(nums) + 1) if nums else 1:03d}"

    def propose(self, entry: Entry, *, line_id: str, run_id: str) -> Entry:
        problems = check_proposal(entry)
        if problems:
            raise ValueError("; ".join(problems))
        meta = {
            "id": self.next_id(id_prefix(line_id)),
            "title": str(entry.meta["title"])[:200],
            "applies_to": [str(x) for x in entry.meta.get("applies_to") or [line_id]],
            "owner_role": "domain_expert",
            "status": "proposed",
            "source_run": run_id,
            "source_correction": str(entry.meta["source_correction"])[:1000],
            "proposed_at": now_iso(),
            "version": 1,
        }
        out = Entry(meta, entry.body)
        write_text(self.root / "proposed" / f"{meta['id']}.md", render(out))
        return out

    def decide(self, entry_id: str, *, approve: bool, role: str, note: str = "") -> Entry:
        found = self.find(entry_id)
        if found is None:
            raise KeyError(entry_id)
        status, entry = found
        if status != "proposed":
            raise ValueError(f"{entry_id} is {status}, not proposed")
        target = "approved" if approve else "retired"
        entry.meta.update(
            {"status": target, "reviewed_by_role": role, "reviewed_at": now_iso()}
        )
        if note:
            entry.meta["review_note"] = note[:1000]
        write_text(self.root / target / f"{entry_id}.md", render(entry))
        (self.root / "proposed" / f"{entry_id}.md").unlink()
        return entry
