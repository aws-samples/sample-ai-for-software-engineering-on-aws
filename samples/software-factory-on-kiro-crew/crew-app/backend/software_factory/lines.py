"""Line definitions: load the YAML files and run the validation rules from line-definitions/README.md.

shortcut: YAML is parsed with the PyYAML that ships inside the Kiro Crew gateway; if a gateway stops
shipping it, carry a small YAML subset parser with the app instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

#: Fields a line definition must have (rule 1). Dotted paths into the YAML document.
REQUIRED_FIELDS = (
    "schema_version",
    "line.id",
    "line.name",
    "line.task_types",
    "owners.line_owner",
    "owners.product_owner",
    "owners.domain_expert",
    "owners.engineers",
    "owners.release_owner",
    "intake.label",
    "knowledge.sources",
    "knowledge.write_back",
    "knowledge.reviewer",
    "loops.requirement.stages",
    "loops.build.stages",
    "review_points",
    "guardrails.policy_profile",
    "guardrails.always_ask",
    "end_state",
    "limits.max_retries_per_stage",
)

#: Review points every line declares (rule 3).
REQUIRED_REVIEW_POINTS = ("requirements", "design", "release")


@dataclass
class Check:
    rule: int
    title: str
    ok: bool
    detail: str = ""


@dataclass
class Line:
    id: str
    path: str
    doc: dict[str, Any]
    text: str
    checks: list[Check] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    def stages(self, loop: str) -> list[dict[str, Any]]:
        return list(((self.doc.get("loops") or {}).get(loop) or {}).get("stages") or [])

    def owner_for(self, review_point: str) -> str:
        rp = (self.doc.get("review_points") or {}).get(review_point) or {}
        return str(rp.get("decided_by", ""))

    def to_api(self) -> dict[str, Any]:
        d = self.doc
        return {
            "id": self.id,
            "file": Path(self.path).name,
            "name": _get(d, "line.name"),
            "description": _get(d, "line.description"),
            "task_types": _get(d, "line.task_types") or [],
            "owners": d.get("owners") or {},
            "intake_label": _get(d, "intake.label"),
            "knowledge": d.get("knowledge") or {},
            "loops": {k: self.stages(k) for k in ("requirement", "build")},
            "review_points": d.get("review_points") or {},
            "guardrails": d.get("guardrails") or {},
            "end_state": d.get("end_state"),
            "limits": d.get("limits") or {},
            "valid": self.valid,
            "checks": [c.__dict__ for c in self.checks],
            "yaml": self.text,
        }


def _get(doc: Any, dotted: str, default: Any = None) -> Any:
    cur = doc
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (str, list, dict)) and not value:
        return False
    return not (isinstance(value, str) and value.startswith("<"))


def load_policy(path: Path) -> dict[str, Any]:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return {}


def validate(doc: Any, policies: dict[str, dict[str, Any]]) -> list[Check]:
    if not isinstance(doc, dict):
        return [Check(1, "Required fields are present", False, "the file is not a YAML mapping")]
    checks: list[Check] = []

    missing = [f for f in REQUIRED_FIELDS if not _present(_get(doc, f, None))]
    checks.append(Check(1, "Required fields are present", not missing, ", ".join(missing)))

    # Rule 2 in line-definitions/README.md says each stage names a judge. The draft schema's own
    # stages `align` and `release` name only a review point, so this check accepts a judge OR a
    # review point.
    # TODO(@xg-gh-25): confirm whether a stage with only a review point is valid.
    bad: list[str] = []
    for loop in ("requirement", "build"):
        stages = _get(doc, f"loops.{loop}.stages") or []
        if not stages:
            bad.append(f"{loop}: no stages")
        for st in stages:
            if not isinstance(st, dict) or not (st.get("judge") or st.get("review_point")):
                bad.append(f"{loop}: stage {st!r} names no judge or review point")
    checks.append(Check(2, "Each loop has stages, and each stage names a judge or a review point", not bad, "; ".join(bad)))

    declared = _get(doc, "review_points") or {}
    rp_missing = [rp for rp in REQUIRED_REVIEW_POINTS if rp not in declared]
    used = {
        st.get("review_point")
        for loop in ("requirement", "build")
        for st in (_get(doc, f"loops.{loop}.stages") or [])
        if isinstance(st, dict) and st.get("review_point")
    }
    undeclared = sorted(u for u in used if u not in declared)
    detail = ", ".join([f"missing {m}" for m in rp_missing] + [f"used but not declared: {u}" for u in undeclared])
    checks.append(Check(3, "The requirements, design and release review points are declared", not detail, detail))

    profile_name = _get(doc, "guardrails.policy_profile")
    profile = policies.get(str(profile_name))
    always = _get(doc, "guardrails.always_ask") or []
    if profile is None:
        checks.append(Check(4, "Every always-ask action is in the policy profile's approval list", False, f"policy profile {profile_name!r} not found"))
    else:
        approval = set(profile.get("approval_required") or [])
        not_listed = [a for a in always if a not in approval]
        checks.append(Check(4, "Every always-ask action is in the policy profile's approval list", not not_listed, ", ".join(not_listed)))

    end_state = _get(doc, "end_state")
    checks.append(Check(5, "end_state is set", _present(end_state) and end_state in ("merged", "released"), str(end_state or "")))
    return checks


def load_lines(lines_dir: Path, policies_dir: Path) -> list[Line]:
    policies = {p.stem: load_policy(p) for p in sorted(policies_dir.glob("*.yaml"))}
    out: list[Line] = []
    for path in sorted(lines_dir.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            out.append(Line(path.stem, str(path), {}, text, [Check(1, "The file parses as YAML", False, str(exc)[:200])]))
            continue
        line_id = str(_get(doc, "line.id") or path.stem) if isinstance(doc, dict) else path.stem
        out.append(Line(line_id, str(path), doc if isinstance(doc, dict) else {}, text, validate(doc, policies)))
    return out


def resolve(lines: list[Line], label: str) -> tuple[Line | None, str]:
    """The one valid line whose intake label is *label*, or None and the reason."""
    matches = [ln for ln in lines if _get(ln.doc, "intake.label") == label]
    if not matches:
        return None, f"no line definition takes the label {label!r}"
    if len(matches) > 1:
        return None, f"{len(matches)} line definitions take the label {label!r}"
    line = matches[0]
    if not line.valid:
        failed = ", ".join(f"rule {c.rule}" for c in line.checks if not c.ok)
        return None, f"line {line.id} fails validation ({failed})"
    return line, ""
