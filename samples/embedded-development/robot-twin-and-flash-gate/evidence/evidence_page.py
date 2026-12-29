#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""evidence/evidence-page.sh: the evidence page of one independent rerun, from its results directory [TR §7.3].

Reads `<results>/<check>.json` of the checks (checks/README.md), the SBOMs in `<results>/artifacts/`, and the bench's
action record of the run (`<results>/bench-actions.jsonl`, or `--actions`), and writes `<results>/evidence.md`
(or `--out`): one source commit with both build digests, every result as its file says it with its evidence tier and
never above it, what each tier cannot show (quoted from the scenario page), the twin version and its measured error,
both SBOMs, each flash with the image the bootloader kept, the approvals of flashes and test moves, and the frozen
requirement's SHA-256.

Exit 0 when the page is written; 1 when the results directory is refused (a symbolic link, results of more than one
commit, a file that no longer has the SHA-256 a result recorded for it, a result file that cannot be read), with no page
written; 2 on a usage error. Python 3's standard library only. Reads nothing under rehearsal/.
"""

import json
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "checks" / "lib"))
import common as c  # noqa: E402 - the checks' shared code: sha256, the parser, the verdicts, the scenario's folders

ORDER = ("build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin", "backtoback")
OPTIONAL = ("backtoback",)  # the model-based profile's check: listed only when its result is there
COMMITLESS = ("fidelity", "twin")  # they judge the twin build they are given and record no commit
TIERS = ("mock", "simulation", "emulation", "device")
# The highest tier each check's evidence can have (checks/README.md, "Tier of its evidence"); None: the check judges
# the source, the build or the knowledge, not behaviour, so its result has no test tier. back-to-back runs on the host
# (SIL) and on the emulated board (PIL), so emulation at most.
TOP_TIER = {"build": None, "static": None, "unit": "mock", "size": None, "trace": None, "sbom": None,
            "fidelity": "simulation", "twin": "simulation", "backtoback": "emulation"}
# shortcut: the bench has only the emulated board (docs/kiro-crew-app.md D1); a device profile labels its own entries.
BENCH_TIER = "emulation"
SBOMS = (("controller", "rb1_fw.spdx.json"), ("bootloader", "bootloader.spdx.json"))
ACTIONS = "bench-actions.jsonl"
REASONS_SHOWN = 10
REHEARSAL = c.SAMPLE_DIR / "rehearsal"
FREEZE_RECORD = c.CHECKS_DIR / "frozen.json"  # the person's approval of the freeze (checks/README.md)


class Refused(Exception):
    """The results directory cannot be shown as one rerun's evidence: exit 1, no page."""


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def short(sha):
    return f"`{sha}`" if sha else "none recorded"


def guarded(path):
    """*path*, unless it is under rehearsal/ (the facilitators' answer keys), which the page never reads."""
    p = pathlib.Path(path).resolve()
    if p == REHEARSAL.resolve() or REHEARSAL.resolve() in p.parents:
        raise Refused(f"{path} is under rehearsal/, which the evidence page does not read")
    return p


def read_json(path):
    if path.is_symlink():
        raise Refused(f"{path.name} is a symbolic link; the page reads only the results' own files")
    guarded(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Refused(f"{path.name} cannot be read as JSON: {e}") from e


def tier_quotes():
    """What each tier cannot show, quoted from the scenario page (section 3, "Evidence tiers" and "What the twin is
    trusted for"). A Usage error when the page no longer has those sentences: the generator does not make them up."""
    text = " ".join((c.SAMPLE_DIR / "README.md").read_text(encoding="utf-8").split())
    m = re.search(r"\*\*Evidence tiers\.\*\* (.*?)\*\*What the twin is trusted for\.\*\* (.*?) The three gates", text)
    if not m:
        raise c.Usage("README.md has no \"Evidence tiers\" and \"What the twin is trusted for\" paragraphs to quote")
    sentences = re.split(r"(?<=\.)\s+(?=[A-Z])", m.group(1) + " " + m.group(2))

    def find(start):
        hit = next((s for s in sentences if s.startswith(start)), None)
        if hit is None:
            raise c.Usage(f"README.md no longer says \"{start} …\" in its evidence tiers; the page quotes it")
        return hit

    mock = re.search(r"\*mock\* \(([^)]*)\)", m.group(1))
    if not mock:
        raise c.Usage("README.md no longer defines the mock tier")
    never = find("Simulation and emulation results are never reported")
    return {
        "mock": f"*mock* ({mock.group(1)}): the code alone, without the twin's plant, the Cortex-M build or the "
                "robot.",
        "simulation": f"{find('The twin runs the host build')} {find('It does not show that the robot is safe')} "
                      f"{never}",
        "emulation": f"{find('The emulator runs the Cortex-M build')} {never}",
        "device": "No device result in this release: device evidence needs a real robot, in the optional device "
                  "profile only, and nothing on this page is device evidence.",
    }


def shown_tier(name, res):
    """(the tier the page shows, a note): the result's own tier, never above what its check can give."""
    top = TOP_TIER.get(name)
    said = res.get("tier")
    if top is None:
        note = "" if said in (None, "n/a") else f" (the result says {said}; this check judges no behaviour)"
        return "n/a: source, build or knowledge, no test tier", note
    if said not in TIERS:
        return "not labelled", f" (the result says {said!r})" if said not in (None, "") else ""
    if TIERS.index(said) > TIERS.index(top):
        return top, f" (the result says {said}; {name} gives {top} evidence at most)"
    return said, ""


def original_root(build):
    """The results directory the checks wrote (their recorded paths are absolute), from build.json's controller
    image (`<root>/artifacts/rb1_fw.bin`); None when build.json does not say."""
    path = ((build.get("details") or {}).get("artifacts") or {}).get("controller_image", {}).get("path")
    if isinstance(path, str) and path.endswith("/artifacts/rb1_fw.bin"):
        return path[: -len("/artifacts/rb1_fw.bin")]
    return None


def recorded_files(got):
    """Every (file, SHA-256) a result recorded: build.json's artifacts and each result's inputs."""
    for name, res in got.items():
        arts = ((res.get("details") or {}).get("artifacts") or {}) if name == "build" else {}
        for key, rec in list(arts.items()) + list((res.get("inputs") or {}).items()):
            if isinstance(rec, dict) and isinstance(rec.get("path"), str) and rec.get("sha256"):
                yield name, key, rec["path"], rec["sha256"]


def integrity(results, got):
    """Checks every recorded file that belongs to the results directory against its recorded SHA-256 (a Refused on a
    mismatch or a symbolic link). → (verified, not in this directory). Recorded files outside it (the knowledge, the
    twin's build) are not read here; the checks that recorded them judged them."""
    root = original_root(got.get("build", {})) or str(results)
    verified, absent = [], []
    for check, key, path, sha in recorded_files(got):
        if path != root and not path.startswith(root.rstrip("/") + "/"):
            continue
        rel = path[len(root.rstrip("/")) + 1:]
        local = results / rel
        if any(part == ".." for part in pathlib.PurePosixPath(rel).parts):
            raise Refused(f"{check}.json records {key} outside the results directory ({rel})")
        if local.is_symlink() or any(p.is_symlink() for p in local.parents if results in p.parents):
            raise Refused(f"{rel} ({check}.json, {key}) is a symbolic link")
        guarded(local)
        if not local.is_file():
            absent.append(f"{rel} ({check}.json, {key})")
            continue
        if c.sha256(local) != sha:
            raise Refused(f"{rel} no longer has the SHA-256 {check}.json recorded for {key} ({sha[:12]}…)")
        verified.append(rel)
    return sorted(set(verified)), sorted(set(absent))


def one_commit(got):
    """The one source commit the results judged; a Refused when they judged more than one, or none. fidelity and twin
    name no commit of their own (they judge the twin build they are given), so they do not count. Every other check
    records the commit it judged before it gives a PASS or a FAIL (checks/lib/common.py), so such a result without
    one is not a check's own: refused. A BLOCKED one may have stopped before it knew the commit."""
    for name, res in got.items():
        if name not in COMMITLESS and not res.get("commit") and res.get("verdict") != c.BLOCKED:
            raise Refused(f"{name}.json is {res.get('verdict')} and records no commit; checks/{name}.sh records the "
                          "commit it judged")
    commits = {res.get("commit") for res in got.values() if res.get("commit")}
    if len(commits) > 1:
        raise Refused("the results are of more than one commit: " + ", ".join(sorted(commits)))
    if not commits:
        raise Refused("no result names the commit it judged; there is no source commit to link the builds to")
    return commits.pop()


def read_actions(path):
    if path is None or not path.exists():
        return None
    if path.is_symlink():
        raise Refused(f"{path.name} is a symbolic link")
    guarded(path)
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError as e:
                raise Refused(f"{path.name} line {n} is not JSON: {e}") from e
    return out


def sbom_section(results):
    lines = ["## Software bills of materials", ""]
    for image, name in SBOMS:
        p = results / "artifacts" / name
        if p.is_symlink():
            raise Refused(f"artifacts/{name} is a symbolic link")
        if not p.is_file():
            lines += [f"### {image.capitalize()} image: `{name}` missing", "",
                      "No SBOM of this image in the results directory.", ""]
            continue
        doc = read_json(p)
        described = [ck.get("checksumValue") for f in doc.get("files") or [] for ck in f.get("checksums") or []
                     if ck.get("algorithm") == "SHA256"]
        lines += [f"### {image.capitalize()} image: `{name}`", "",
                  f"SPDX document `{cell(doc.get('name', '?'))}` ({cell(doc.get('spdxVersion', '?'))}), file SHA-256 "
                  f"`{c.sha256(p)}`; describes the image with SHA-256 {short(described[0] if described else None)}.",
                  "", "| Component | Version | Licence |", "| --- | --- | --- |"]
        for pkg in doc.get("packages") or []:
            lines.append(f"| {cell(pkg.get('name', '?'))} | {cell(pkg.get('versionInfo', ''))} | "
                         f"{cell(pkg.get('licenseConcluded') or pkg.get('licenseDeclared') or '')} |")
        lines.append("")
    return lines


def decision_word(dec):
    if dec is None:
        return "no decision recorded"
    if dec.get("by") == "bench (timeout)":
        return "timed out (nobody answered)"
    return f"{dec.get('verdict', '?')} by {dec.get('by', '?')}"


def bench_section(actions, controller, commit):
    lines = ["## Flashes and test moves", "",
             f"From the bench's action record of this run. Evidence tier: {BENCH_TIER} (the emulated board).", ""]
    if actions is None:
        return lines + ["No action record of the bench in the results directory: no flash or test move is shown, "
                        "and none can be taken as done.", ""]
    requests = {e.get("id"): e for e in actions if e.get("event") == "request"}
    decisions = {e.get("id"): e for e in actions if e.get("event") == "decision"}
    flashes = [e for e in actions if e.get("event") == "flash"]
    lines += ["### Flashes", ""]
    if not flashes:
        lines += ["No flash in the action record.", ""]
    for f in flashes:
        dig, kept = f.get("digests") or {}, f.get("kept") or {}
        result = f.get("result")
        trial = {"confirmed": "confirmed", "reverted": "returned to the previous image"}.get(result, result)
        if not kept:
            keeps = "not recorded"
        elif kept.get("sequence") == f.get("sequence") and kept.get("build_digest") == dig.get("build"):
            keeps = f"the new image (sequence {kept.get('sequence')})"
        else:
            keeps = f"the previous image (sequence {kept.get('sequence')}, build `{kept.get('build_digest')}`)"
        same = "the controller image of this rerun" if controller and dig.get("build") == controller else \
            "**not** the controller image of this rerun"
        src = f.get("source_commit")
        lines += [f"- Flash `{f.get('id')}`: {decision_word(decisions.get(f.get('id')))}; trial start "
                  f"**{cell(trial)}**" + (f" ({cell(f.get('trial'))})" if f.get("trial") and f.get("trial") != result
                                          else "") + f"; the bootloader kept {keeps}.",
                  f"  - Build digest `{dig.get('build')}` ({same}); payload `{dig.get('payload')}`; manifest "
                  f"`{dig.get('manifest')}`; source commit `{src}`"
                  + ("" if not src or src == commit else " (**another commit** than these results)") + ";"
                  + f" self-test {kept.get('selftest', 'not recorded')}." + (f" Why: {cell(f.get('why'))}." if
                                                                          f.get("why") else "")]
    lines.append("")
    lines += ["### Approvals of flashes and test moves", "", "| Request | Action | Digest | Decision |",
              "| --- | --- | --- | --- |"]
    asked = [r for r in requests.values() if r.get("action") in ("flash", "move")]
    for r in asked:
        lines.append(f"| `{r.get('id')}` | {r.get('action')} | `{str(r.get('digest'))[:12]}` | "
                     f"{cell(decision_word(decisions.get(r.get('id'))))} |")
    if not asked:
        lines.append("| — | — | — | no request in the action record |")
    refusals = [e for e in actions if e.get("event") == "gate" and e.get("passed") is False]
    lines.append("")
    if refusals:
        lines += ["Refused by the gate:", ""] + [f"- {e.get('action')}" + (f" `{e.get('id')}`" if e.get("id") else "")
                                                 + f": {cell(e.get('why', ''))}" for e in refusals] + [""]
    moves = [e for e in actions if e.get("event") == "move"]
    lines += ["### Test moves", ""]
    if not moves:
        lines += ["No test move in the action record.", ""]
    for m in moves:
        a = m.get("answer") or {}
        lines.append(f"- Move `{m.get('id')}`: {decision_word(decisions.get(m.get('id')))}; "
                     + (f"failed: {cell(m.get('why'))}" if m.get("result") == "failed" else
                        f"ended {cell(m.get('stopped'))}; build `{m.get('build_digest')}`, {a.get('frames')} frames, "
                        f"largest wheel speed {a.get('max_wheel_mm_s')} mm/s, motion off after: "
                        f"{a.get('motion_disabled_after')}"))
    return lines + [""]


def freeze_record(frozen):
    """The person's approval of the freeze (checks/frozen.json), and whether it froze what trace.sh read."""
    p = FREEZE_RECORD
    if not p.is_file():
        return ["No freeze record (`checks/frozen.json`): nobody approved a freeze of these files."]
    rec = read_json(p)
    if not isinstance(rec, dict):
        return ["`checks/frozen.json` is not a freeze record."]
    approved, files = rec.get("approved") or {}, rec.get("files") or {}
    same = bool(frozen) and all(files.get(k) == v for k, v in frozen.items())
    return [f"Freeze record (`checks/frozen.json`): {cell(rec.get('status', '?'))}, approved by "
            f"{cell(approved.get('by', '?'))} on {cell(approved.get('at', '?'))}; its SHA-256 values "
            + ("are those trace.sh read." if same else "are **not** all those trace.sh read.")]


def page(results, got, actions, verified, absent, commit):
    build = got.get("build", {})
    arts = (build.get("details") or {}).get("artifacts") or {}
    controller = (arts.get("controller_image") or {}).get("sha256")
    twinlib = (arts.get("twin_library") or {}).get("sha256")
    local = any(res.get("local") for res in got.values()) or str(commit or "").endswith("-dirty")
    lines = ["# Evidence page: REQ-RB1-007, one independent rerun", "",
             "Synthetic sample. Every result below is as its result file says, labelled by its evidence tier and "
             "never reported above it. Sign-off is on the board; this page records no decision.", "",
             "## Source and builds", "",
             f"- Source commit: `{commit or 'none recorded'}`" + (" (**uncommitted changes, --local**: not a release)"
                                                                 if local else ""),
             f"- Controller build (Cortex-M, `rb1_fw.bin`) SHA-256: {short(controller)}",
             f"- Host build (the twin's library, `librb1_fil`) SHA-256: {short(twinlib)}",
             "- " + ("**No build result**: no digest is linked to this commit." if not build else
                     f"Both recorded by `checks/build.sh` from this commit, verdict **{build.get('verdict')}**."
                     if build.get("commit") == commit else
                     f"`checks/build.sh` names no commit (verdict **{build.get('verdict')}**): its digests are not "
                     "linked to this commit."), ""]

    trace = got.get("trace")
    lines += ["## Frozen requirement", ""]
    if trace is None:
        lines += ["No result of `checks/trace.sh`: which requirement was frozen is not shown.", ""]
    else:
        lines += [f"`checks/trace.sh`: **{trace.get('verdict')}**. SHA-256 of each frozen file it read "
                  "(relative to `knowledge/`):", ""]
        frozen = {k: v.get("sha256") for k, v in (trace.get("inputs") or {}).items() if isinstance(v, dict)}
        lines += [f"- `{k}`: {short(v)}" for k, v in sorted(frozen.items())] or ["- none recorded"]
        lines += [""] + freeze_record(frozen) + [""]
    fid, twin = got.get("fidelity"), got.get("twin")
    fd = (fid or {}).get("details") or {}
    manifest = ((fid or {}).get("inputs") or {}).get("dataset_manifest", {}).get("sha256") or \
        fd.get("dataset_manifest_sha256")
    lines += [f"Recorded pushes' manifest SHA-256 (the fidelity result's input): {short(manifest)}.", ""]

    lines += ["## The twin", ""]
    if fid is None:
        lines += ["No result of `checks/fidelity.sh`: the twin's error is not shown, and the twin's verdict is not "
                  "evidence.", ""]
    else:
        lines.append(f"Fidelity verdict: **{fid.get('verdict')}** ({cell(fid.get('summary', ''))}).")
        if fd.get("twin_version"):
            n = len(fd.get("pushes") or [])
            ok = sum(1 for p in fd.get("pushes") or [] if p.get("passed"))
            lines.append(f"Twin version `{fd['twin_version']}`; measured error on the recorded pushes: {ok} of {n} "
                         f"pushes within the verification plan [VP §5], largest peak tilt error "
                         f"{fd.get('max_peak_err_rel')}, time to recover {fd.get('max_stable_err_s')} s, J_err "
                         f"{fd.get('max_j_err_n_s')} N·s. The error is measured against synthetic recordings, not a "
                         "robot.")
        fw = fd.get("firmware") or {}
        if fw.get("source_commit"):
            lines.append(f"The pushes were replayed with the firmware of commit `{fw['source_commit']}`"
                         + ("." if fw["source_commit"] == commit else ", not the commit of these results (the "
                            "verification plan measures the error with the release firmware [VP §5])."))
        else:
            lines.append("No twin version and no measured error in the result: the twin's error was not measured.")
        if (twin or {}).get("verdict") == c.PASS and fid.get("verdict") != c.PASS:
            lines.append(f"**Note:** `twin.json` says PASS while the fidelity verdict is {fid.get('verdict')}; "
                         "checks/README.md says `checks/twin.sh` is BLOCKED until `checks/fidelity.sh` passes. "
                         "Both are shown as their files say.")
        tv = ((twin or {}).get("details") or {}).get("twin_version")
        if tv and fd.get("twin_version") and tv != fd["twin_version"]:
            lines.append(f"**`checks/twin.sh` ran twin `{tv}`, another version than the fidelity result.**")
        lines += ["", "Context of use [VP §1]: the twin decides whether a candidate may go on to the flash gate. "
                  "It does not show that the robot is safe.", ""]

    lines += ["## Check results", "", "| Check | Verdict | Evidence tier | Result |", "| --- | --- | --- | --- |"]
    for name in ORDER:
        if name in OPTIONAL and name not in got:
            continue
        res = got.get(name)
        if res is None:
            lines.append(f"| `{name}` | **missing** (no `{name}.json`) | — | not run, or its result is not here |")
            continue
        tier, note = shown_tier(name, res)
        lines.append(f"| `{name}` | **{cell(res.get('verdict'))}** | {tier}{cell(note)} | "
                     f"{cell(res.get('summary', ''))} |")
    lines.append("")
    for name in ORDER:
        res = got.get(name)
        if res and res.get("verdict") != c.PASS and res.get("reasons"):
            rs = [str(x) for x in res["reasons"]]
            lines += [f"Why `{name}` is {cell(res.get('verdict'))}:", ""] + [f"- {cell(x)}" for x in rs[:REASONS_SHOWN]]
            if len(rs) > REASONS_SHOWN:
                lines.append(f"- … {len(rs) - REASONS_SHOWN} more in `{name}.json`")
            lines.append("")

    quotes = tier_quotes()
    lines += ["## What each tier cannot show", ""] + [f"- **{t}**: {quotes[t]}" for t in TIERS] + [""]
    lines += sbom_section(results)
    lines += bench_section(actions, controller, commit)
    lines += ["## Integrity", "",
              f"{len(verified)} file(s) of this results directory have the SHA-256 their result recorded."]
    if absent:
        lines += ["Recorded but not in this results directory (not checked, not evidence):", ""]
        lines += [f"- `{a}`" for a in absent]
    lines.append("")
    return "\n".join(lines)


def generate(results, actions_path=None, out=None):
    """Writes the page; → its path. Refused or c.Usage when it cannot."""
    raw = pathlib.Path(results)
    if raw.is_symlink():
        raise Refused(f"{raw} is a symbolic link; give the results directory itself")
    if not raw.is_dir():
        raise c.Usage(f"{raw} is not a directory")
    results = guarded(raw)
    out = pathlib.Path(out) if out else results / "evidence.md"
    try:
        got = {}
        for name in ORDER:
            p = results / f"{name}.json"
            if p.exists() or p.is_symlink():
                data = read_json(p)
                if not isinstance(data, dict) or data.get("check") != name:
                    raise Refused(f"{name}.json is not a result of checks/{name}.sh")
                got[name] = data
        commit = one_commit(got)
        verified, absent = integrity(results, got)
        actions = read_actions(pathlib.Path(actions_path) if actions_path else results / ACTIONS)
        text = page(results, got, actions, verified, absent, commit)
    except Refused:
        if out.is_file() and not out.is_symlink():
            out.unlink()  # a page left from before would read as this directory's
        raise
    tmp = out.with_name(out.name + ".tmp")
    # A check of the same rerun can write this folder: whatever is at the temporary name (a link left there included)
    # is removed, and the page goes only into a file created here, never through a link.
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, out)
    return out


def main(argv=None):
    p = c.Parser(prog="evidence/evidence-page.sh")
    p.add_argument("--results", required=True, help="the results directory of the independent rerun")
    p.add_argument("--actions", default=None, help=f"the run's bench action record (default: <results>/{ACTIONS})")
    p.add_argument("--out", default=None, help="default: <results>/evidence.md")
    try:
        args = p.parse_args(argv)
        out = generate(args.results, args.actions, args.out)
    except c.Usage as e:
        print(f"evidence-page: usage error: {e}", file=sys.stderr)
        return 2
    except Refused as e:
        print(f"evidence-page: refused, no page written: {e}", file=sys.stderr)
        return 1
    print(f"evidence page: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
