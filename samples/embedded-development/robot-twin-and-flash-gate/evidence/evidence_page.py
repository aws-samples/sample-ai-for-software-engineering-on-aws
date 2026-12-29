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
written; 2 on a usage error. A page left from before is removed before anything is read, so only exit 0 leaves a page.
Python 3's standard library only. Of the scenario folder it reads only checks/, evidence/ and README.md; nothing under
rehearsal/.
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
# The types of a result's fields (common.Result); a result with another type is not a check's own.
FIELD_TYPES = {"verdict": (str,), "commit": (str, type(None)), "tier": (str, type(None)), "summary": (str,),
               "inputs": (dict,), "details": (dict,), "reasons": (list,)}
# Line breaks (\r, \n, \u2028 and the other control characters) would start a new line of the page.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class Refused(Exception):
    """The results directory cannot be shown as one rerun's evidence: exit 1, no page."""


def text(value):
    """*value*, from a result, an SBOM, the freeze record or the action record, as text of one line of the page: every
    such value goes through here. A line break or another control character becomes a space, so a value cannot start
    a line of its own; a backslash, `|` and `<` are escaped, so it cannot end a table cell or open HTML; a backtick
    becomes ', so it cannot end a code span."""
    s = CONTROL.sub(" ", str(value))
    return s.replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace("`", "'")


def code(value):
    return f"`{text(value)}`"


def short(sha):
    return code(sha) if sha else "none recorded"


def obj(value):
    """*value* when it is a JSON object, else {} (a field that is absent or null)."""
    return value if isinstance(value, dict) else {}


def guarded(path):
    """*path*, unless it is under rehearsal/ (the facilitators' answer keys), which the page never reads."""
    p = pathlib.Path(path).resolve()
    if p == REHEARSAL.resolve() or REHEARSAL.resolve() in p.parents:
        raise Refused(f"{path} is under rehearsal/, which the evidence page does not read")
    return p


def regular(path, what=None):
    """A Refused unless *path* is a regular file, not a symbolic link: a FIFO or a device would block the read."""
    what = what or path.name
    if path.is_symlink():
        raise Refused(f"{what} is a symbolic link; the page reads only the results' own files")
    guarded(path)
    if not path.is_file():
        raise Refused(f"{what} is not a regular file")


def read_json(path):
    regular(path)
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise Refused(f"{path.name} cannot be read as JSON: {type(e).__name__}: {text(e)[:200]}") from e


def tier_quotes():
    """What each tier cannot show, quoted from the scenario page (section 3, "Evidence tiers" and "What the twin is
    trusted for"). A Usage error when the page no longer has those sentences: the generator does not make them up."""
    text_ = " ".join((c.SAMPLE_DIR / "README.md").read_text(encoding="utf-8").split())
    m = re.search(r"\*\*Evidence tiers\.\*\* (.*?)\*\*What the twin is trusted for\.\*\* (.*?) The three gates", text_)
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


def original_root(got):
    """The results directory the checks wrote (their recorded paths are absolute): from build.json's controller image
    (`<root>/artifacts/rb1_fw.bin`), else from the build result that size.sh or sbom.sh read (`<root>/build.json`), else
    from the controller SBOM sbom.sh read (`<root>/artifacts/rb1_fw.spdx.json`); None when no result says."""
    arts = obj(obj(got.get("build", {}).get("details")).get("artifacts"))
    tails = [(obj(arts.get("controller_image")).get("path"), "/artifacts/rb1_fw.bin")]
    for name in ("size", "sbom"):
        inputs = obj(got.get(name, {}).get("inputs"))
        tails.append((obj(inputs.get("build_result")).get("path"), "/build.json"))
        tails.append((obj(inputs.get("controller_sbom")).get("path"), "/artifacts/rb1_fw.spdx.json"))
    for path, tail in tails:
        if isinstance(path, str) and path.endswith(tail) and len(path) > len(tail):
            return path[: -len(tail)]
    return None


def recorded_files(got):
    """Every (check, key, file, SHA-256) a result recorded: build.json's artifacts and each result's inputs."""
    for name, res in got.items():
        arts = obj(res["details"].get("artifacts")) if name == "build" else {}
        for key, rec in list(arts.items()) + list(res["inputs"].items()):
            if isinstance(rec, dict) and isinstance(rec.get("path"), str) and rec.get("sha256"):
                yield name, key, rec["path"], rec["sha256"]


def integrity(results, got):
    """Checks every recorded file that belongs to the results directory against its recorded SHA-256 (a Refused on a
    mismatch or a symbolic link). → {"verified": [rel], "absent": [(rel, check, key)],
    "outside": [(check, key, path)], "status": {(check, key): "verified" | "absent" | "outside"}}. Recorded files outside
    the directory (the knowledge, the twin's build) are listed, not read; the checks that recorded them judged them."""
    root = (original_root(got) or str(results)).rstrip("/")
    out = {"verified": set(), "absent": set(), "outside": set(), "status": {}}
    for check, key, path, sha in recorded_files(got):
        if not path.startswith(root + "/"):
            out["outside"].add((check, key, path))
            out["status"][(check, key)] = "outside"
            continue
        rel = path[len(root) + 1:]
        local = results / rel
        if any(part == ".." for part in pathlib.PurePosixPath(rel).parts):
            raise Refused(f"{check}.json records {text(key)} outside the results directory ({text(rel)})")
        if local.is_symlink() or any(p.is_symlink() for p in local.parents if results in p.parents):
            raise Refused(f"{text(rel)} ({check}.json, {text(key)}) is a symbolic link")
        guarded(local)
        if not local.is_file():
            out["absent"].add((rel, check, key))
            out["status"][(check, key)] = "absent"
            continue
        if c.sha256(local) != sha:
            raise Refused(f"{text(rel)} no longer has the SHA-256 {check}.json recorded for {text(key)} "
                          f"({text(sha)[:12]}…)")
        out["verified"].add(rel)
        out["status"][(check, key)] = "verified"
    return {k: (v if k == "status" else sorted(v)) for k, v in out.items()}


def one_commit(got):
    """The one source commit the results judged; a Refused when they judged more than one, or none. fidelity and twin
    name no commit of their own (they judge the twin build they are given), so they do not count. Every other check
    records the commit it judged before it gives a PASS or a FAIL (checks/lib/common.py), so such a result without
    one is not a check's own: refused. A BLOCKED one may have stopped before it knew the commit."""
    for name, res in got.items():
        if name not in COMMITLESS and not res.get("commit") and res.get("verdict") != c.BLOCKED:
            raise Refused(f"{name}.json is {text(res.get('verdict'))} and records no commit; checks/{name}.sh records "
                          "the commit it judged")
    commits = {res.get("commit") for res in got.values() if res.get("commit")}
    if len(commits) > 1:
        raise Refused("the results are of more than one commit: " + ", ".join(text(x) for x in sorted(commits)))
    if not commits:
        raise Refused("no result names the commit it judged; there is no source commit to link the builds to")
    return commits.pop()


def read_result(results, name):
    """`<results>/<name>.json` as a result of checks/<name>.sh, or None when there is none."""
    p = results / f"{name}.json"
    if not (p.exists() or p.is_symlink()):
        return None
    data = read_json(p)
    if not isinstance(data, dict) or data.get("check") != name:
        raise Refused(f"{name}.json is not a result of checks/{name}.sh")
    for key, types in FIELD_TYPES.items():
        if key in data and not isinstance(data[key], types):
            raise Refused(f"{name}.json: {key} is a JSON {type(data[key]).__name__}, which no check writes")
    data.setdefault("inputs", {})
    data.setdefault("details", {})
    return data


def read_actions(path):
    """The bench's action record, one JSON object a line; None when there is none. A link (a dangling one included),
    anything but a regular file, a line that is not an object, or bytes that are not UTF-8 are refused."""
    if path is None:
        return None
    if path.is_symlink():
        raise Refused(f"{path.name} is a symbolic link")
    if not path.exists():
        return None
    regular(path)
    try:
        lines = path.read_bytes().decode("utf-8").split("\n")
    except UnicodeDecodeError as e:
        raise Refused(f"{path.name} is not UTF-8: {e}") from e
    out = []
    for n, line in enumerate(lines, 1):
        if line.strip():
            try:
                entry = json.loads(line)
            except (ValueError, RecursionError) as e:
                raise Refused(f"{path.name} line {n} is not JSON: {type(e).__name__}") from e
            if not isinstance(entry, dict):
                raise Refused(f"{path.name} line {n} is not an entry of the action record (a JSON object)")
            out.append(entry)
    return out


def sbom_section(results, controller):
    lines = ["## Software bills of materials", ""]
    for image, name in SBOMS:
        p = results / "artifacts" / name
        if p.is_symlink():
            raise Refused(f"artifacts/{name} is a symbolic link")
        if not p.exists():
            lines += [f"### {image.capitalize()} image: `{name}` missing", "",
                      "No SBOM of this image in the results directory.", ""]
            continue
        doc = read_json(p)
        if not isinstance(doc, dict):
            raise Refused(f"artifacts/{name} is not an SPDX document")
        described = [obj(ck).get("checksumValue") for f in doc.get("files") or [] for ck in obj(f).get("checksums")
                     or [] if obj(ck).get("algorithm") == "SHA256"]
        lines += [f"### {image.capitalize()} image: `{name}`", "",
                  f"SPDX document {code(doc.get('name', '?'))} ({text(doc.get('spdxVersion', '?'))}), file SHA-256 "
                  f"`{c.sha256(p)}`; describes the image with SHA-256 {short(described[0] if described else None)}."]
        if image == "controller":
            if not controller:
                lines.append("Not compared with the controller build: `build.json` records no controller digest.")
            elif described[:1] != [controller]:
                lines.append(f"**This SBOM does not describe the controller build of these results "
                             f"({code(controller)}).**")
            else:
                lines.append("That is the controller build of these results.")
        lines += ["", "| Component | Version | Licence |", "| --- | --- | --- |"]
        for pkg in doc.get("packages") or []:
            pkg = obj(pkg)
            lines.append(f"| {text(pkg.get('name', '?'))} | {text(pkg.get('versionInfo', ''))} | "
                         f"{text(pkg.get('licenseConcluded') or pkg.get('licenseDeclared') or '')} |")
        lines.append("")
    return lines


def why_text(why):
    """A refusal's reasons: the gate records one string, or the physical gate's list of conditions."""
    return "; ".join(text(w) for w in why) if isinstance(why, list) else text(why)


def decision_word(dec):
    if dec is None:
        return "no decision recorded"
    if dec.get("by") == "bench (timeout)":
        return "timed out (nobody answered)"
    return f"{text(dec.get('verdict', '?'))} by {text(dec.get('by', '?'))}"


def image_words(kept):
    return f"sequence {text(kept.get('sequence'))}, build {short(kept.get('build_digest'))}"


def flash_line(f, decisions, controller, commit, later):
    dig, kept = obj(f.get("digests")), obj(f.get("kept"))
    result = f.get("result")
    trial = {"confirmed": "confirmed", "reverted": "returned to the previous image"}.get(result, result)
    same = kept and kept.get("sequence") == f.get("sequence") and kept.get("build_digest") == dig.get("build")
    if not kept:
        keeps = "not recorded"
    elif result == "reverted":
        keeps = f"the previous image ({image_words(kept)})" + (
            ", the same build and sequence as this flash (a re-flash): the new copy was not confirmed" if same else "")
    elif same:
        keeps = f"the new image (sequence {text(kept.get('sequence'))})"
    else:
        keeps = f"another image than this flash's ({image_words(kept)})"
    if later:
        keeps += f"; later, {later} changed the image the board runs"
    is_ctl = "the controller image of this rerun" if controller and dig.get("build") == controller else \
        "**not** the controller image of this rerun"
    src = f.get("source_commit")
    return [f"- Flash {code(f.get('id'))}: {decision_word(decisions.get(f.get('id')))}; trial start "
            f"**{text(trial)}**" + (f" ({text(f.get('trial'))})" if f.get("trial") and f.get("trial") != result
                                    else "") + f"; the bootloader kept {keeps}.",
            f"  - Build digest {code(dig.get('build'))} ({is_ctl}); payload {code(dig.get('payload'))}; manifest "
            f"{code(dig.get('manifest'))}; source commit {code(src)}"
            + ("" if not src or src == commit else " (**another commit** than these results)") + ";"
            + f" self-test {text(kept.get('selftest', 'not recorded'))}."
            + (f" Why: {why_text(f.get('why'))}." if f.get("why") else "")]


def unfinished(action, req, decisions, started):
    """An approved flash or recovery with no outcome in the record (the bench was stopped during it)."""
    rid = req.get("id")
    return (f"- {action.capitalize()} {code(rid)}: {decision_word(decisions.get(rid))}; **no outcome recorded**"
            + ("; its write had started (`write … started`), so what the flash holds is not known from this record"
               if rid in started else "") + ".")


def bench_section(actions, controller, commit):
    lines = ["## Flashes and test moves", "",
             f"From the bench's action record of this run. Evidence tier: {BENCH_TIER} (the emulated board).", ""]
    if actions is None:
        return lines + ["No action record of the bench in the results directory: no flash or test move is shown, "
                        "and none can be taken as done.", ""]
    requests = {e.get("id"): e for e in actions if e.get("event") == "request"}
    decisions = {e.get("id"): e for e in actions if e.get("event") == "decision"}
    started = {e.get("id") for e in actions if e.get("event") == "write" and e.get("stage") == "started"}
    done = {e.get("id") for e in actions if e.get("event") in ("flash", "recover")}
    writes = [(i, e) for i, e in enumerate(actions) if e.get("event") in ("flash", "recover")]
    pending = {a: [r for r in requests.values() if r.get("action") == a and r.get("id") not in done
                   and obj(decisions.get(r.get("id"))).get("verdict") == "approved"] for a in ("flash", "recover")}

    lines += ["### Flashes", ""]
    flashes = [(i, e) for i, e in writes if e.get("event") == "flash"]
    if not flashes and not pending["flash"]:
        lines += ["No flash in the action record.", ""]
    for i, f in flashes:
        after = [e for j, e in writes if j > i and e.get("result") != "failed"]
        later = (f"{after[0]['event'] if after[0]['event'] == 'flash' else 'recovery'} {code(after[0].get('id'))}"
                 if after else "")
        lines += flash_line(f, decisions, controller, commit, later)
    lines += [unfinished("flash", r, decisions, started) for r in pending["flash"]]
    lines.append("")

    recoveries = [e for _, e in writes if e.get("event") == "recover"]
    if recoveries or pending["recover"]:
        lines += ["### Recoveries", "", "Restores of a backup of the whole flash, at the operator console.", ""]
        for r in recoveries:
            kept = obj(r.get("kept"))
            lines.append(f"- Recovery {code(r.get('id'))}: {decision_word(decisions.get(r.get('id')))}; "
                         + (f"failed: {why_text(r.get('why'))}." if r.get("result") == "failed" else
                            f"**{text(r.get('result'))}** from backup {code(r.get('backup'))}; the board runs "
                            f"{image_words(kept)}."))
        lines += [unfinished("recover", r, decisions, started) for r in pending["recover"]] + [""]
    end = None  # what the board runs after the last flash, recovery or write the record has
    for e in actions:
        kind = {"flash": "flash", "recover": "recovery"}.get(e.get("event"))
        if kind and obj(e.get("kept")):
            end = f"runs {image_words(obj(e.get('kept')))} ({kind} {code(e.get('id'))})"
        elif kind and e.get("result") == "failed":
            end = f"runs an image that is not known: {kind} {code(e.get('id'))} failed"
        elif e.get("event") == "write" and e.get("stage") == "started" and e.get("id") not in done:
            end = (f"runs an image that is not known: the write of {code(e.get('id'))} started and no outcome is "
                   "recorded")
    if end:
        lines += [f"At the end of the record the board {end}.", ""]

    lines += ["### Approvals of flashes, recoveries and test moves", "", "| Request | Action | Digest | Decision |",
              "| --- | --- | --- | --- |"]
    asked = [r for r in requests.values() if r.get("action") in ("flash", "recover", "move")]
    for r in asked:
        lines.append(f"| {code(r.get('id'))} | {text(r.get('action'))} | {code(str(r.get('digest'))[:12])} | "
                     f"{decision_word(decisions.get(r.get('id')))} |")
    if not asked:
        lines.append("| — | — | — | no request in the action record |")
    refusals = [e for e in actions if e.get("event") == "gate" and e.get("passed") is False]
    lines.append("")
    if refusals:
        lines += ["Refused by the gate:", ""] + [f"- {text(e.get('action'))}" + (f" {code(e.get('id'))}" if e.get("id")
                                                                                 else "")
                                                 + f": {why_text(e.get('why', ''))}" for e in refusals] + [""]
    moves = [e for e in actions if e.get("event") == "move"]
    lines += ["### Test moves", ""]
    if not moves:
        lines += ["No test move in the action record.", ""]
    for m in moves:
        a = obj(m.get("answer"))
        lines.append(f"- Move {code(m.get('id'))}: {decision_word(decisions.get(m.get('id')))}; "
                     + (f"failed: {why_text(m.get('why'))}" if m.get("result") == "failed" else
                        f"ended {text(m.get('stopped'))}; build {code(m.get('build_digest'))}, {text(a.get('frames'))} "
                        f"frames, largest wheel speed {text(a.get('max_wheel_mm_s'))} mm/s, motion off after: "
                        f"{text(a.get('motion_disabled_after'))}"))
    return lines + [""]


def freeze_record(frozen):
    """The person's approval of the freeze (checks/frozen.json), and whether it froze what trace.sh read."""
    p = FREEZE_RECORD
    if not (p.exists() or p.is_symlink()):
        return ["No freeze record (`checks/frozen.json`): nobody approved a freeze of these files."]
    rec = read_json(p)
    if not isinstance(rec, dict):
        return ["`checks/frozen.json` is not a freeze record."]
    approved, files = obj(rec.get("approved")), obj(rec.get("files"))
    same = bool(frozen) and all(files.get(k) == v for k, v in frozen.items())
    return [f"Freeze record (`checks/frozen.json`): {text(rec.get('status', '?'))}, approved by "
            f"{text(approved.get('by', '?'))} on {text(approved.get('at', '?'))}; its SHA-256 values "
            + ("are those trace.sh read." if same else "are **not** all those trace.sh read.")]


def build_digest(sha, key, status):
    """A build digest, with whether its file is in the results directory and has it."""
    if not sha:
        return "none recorded"
    return code(sha) + {"verified": "",
                        "absent": ", recorded by `checks/build.sh`; **the file is not in this results directory** "
                                  "(not checked)",
                        "outside": ", recorded outside this results directory (not checked)"}.get(
        status.get(("build", key)), " (no file recorded with it; not checked)")


def twin_library(twin, twinlib):
    """(lines, mark for the twin's row): which library checks/twin.sh tested, against the host build of these results.
    A twin result that is not BLOCKED tested a candidate's library (`details.lib_sha256`, its input `library`); one
    for another library than build.json's `twin_library`, or that names none, is no evidence for this commit, so its
    row is marked and a bold note says so. Its verdict is shown as its file says."""
    if twin is None or twin.get("verdict") == c.BLOCKED:
        return [], ""
    d = twin["details"]
    lib, given = d.get("lib_sha256"), obj(twin["inputs"].get("library")).get("sha256")
    tested = {x for x in (lib, given) if x}
    what = (f"`checks/twin.sh` ({text(twin.get('verdict'))}) tested candidate "
            f"{code(d['candidate']) if d.get('candidate') else '(none recorded)'}, library SHA-256 {short(lib)}"
            + ("" if given == lib else f" (its input `library`: {short(given)})"))
    if twinlib and tested == {twinlib}:
        return [f"{what}: the host build of these results."], ""
    if not tested:
        return [f"**Note:** {what}. **It records no SHA-256 of the library it tested, so its verdict is not linked "
                "to the host build of these results.**"], " (**tested library not recorded**)"
    return [f"**Note:** {what}. **That is not the host build of these results ({short(twinlib)}): its verdict is "
            "not evidence for this commit.**"], " (**another library**)"


def page(results, got, actions, found, commit):
    build = got.get("build", {})
    arts = obj(obj(build.get("details")).get("artifacts"))
    controller = obj(arts.get("controller_image")).get("sha256")
    twinlib = obj(arts.get("twin_library")).get("sha256")
    local = any(res.get("local") for res in got.values()) or str(commit or "").endswith("-dirty")
    lines = ["# Evidence page: REQ-RB1-007, one independent rerun", "",
             "Synthetic sample. Every result below is as its result file says, labelled by its evidence tier and "
             "never reported above it. Sign-off is on the board; this page records no decision.", "",
             "## Source and builds", "",
             f"- Source commit: {code(commit) if commit else '`none recorded`'}"
             + (" (**uncommitted changes, --local**: not a release)" if local else ""),
             f"- Controller build (Cortex-M, `rb1_fw.bin`) SHA-256: "
             f"{build_digest(controller, 'controller_image', found['status'])}",
             f"- Host build (the twin's library, `librb1_fil`) SHA-256: "
             f"{build_digest(twinlib, 'twin_library', found['status'])}",
             "- " + ("**No build result**: no digest is linked to this commit." if not build else
                     f"Both recorded by `checks/build.sh` from this commit, verdict **{text(build.get('verdict'))}**."
                     if build.get("commit") == commit else
                     f"`checks/build.sh` names no commit (verdict **{text(build.get('verdict'))}**): its digests are "
                     "not linked to this commit."), ""]

    trace = got.get("trace")
    lines += ["## Frozen requirement", ""]
    if trace is None:
        lines += ["No result of `checks/trace.sh`: which requirement was frozen is not shown.", ""]
    else:
        lines += [f"`checks/trace.sh`: **{text(trace.get('verdict'))}**. SHA-256 of each frozen file it read "
                  "(relative to `knowledge/`):", ""]
        frozen = {k: v.get("sha256") for k, v in trace["inputs"].items() if isinstance(v, dict)}
        lines += [f"- {code(k)}: {short(v)}" for k, v in sorted(frozen.items())] or ["- none recorded"]
        lines += [""] + freeze_record(frozen) + [""]
    fid, twin = got.get("fidelity"), got.get("twin")
    fd = (fid or {}).get("details") or {}
    manifest = obj(obj((fid or {}).get("inputs")).get("dataset_manifest")).get("sha256") or \
        fd.get("dataset_manifest_sha256")
    lines += [f"Recorded pushes' manifest SHA-256 (the fidelity result's input): {short(manifest)}.", ""]

    lines += ["## The twin", ""]
    if fid is None:
        lines += ["No result of `checks/fidelity.sh`: the twin's error is not shown, and the twin's verdict is not "
                  "evidence.", ""]
    else:
        lines.append(f"Fidelity verdict: **{text(fid.get('verdict'))}** ({text(fid.get('summary', ''))}).")
        if fd.get("twin_version"):
            pushes = [obj(p) for p in fd.get("pushes") or []]
            ok = sum(1 for p in pushes if p.get("passed"))
            lines.append(f"Twin version {code(fd['twin_version'])}; measured error on the recorded pushes: {ok} of "
                         f"{len(pushes)} pushes within the verification plan [VP §5], largest peak tilt error "
                         f"{text(fd.get('max_peak_err_rel'))}, time to recover {text(fd.get('max_stable_err_s'))} s, "
                         f"J_err {text(fd.get('max_j_err_n_s'))} N·s. The error is measured against synthetic "
                         "recordings, not a robot.")
        fw = obj(fd.get("firmware"))
        if fw.get("source_commit"):
            lines.append(f"The pushes were replayed with the firmware of commit {code(fw['source_commit'])}"
                         + ("." if fw["source_commit"] == commit else ", not the commit of these results (the "
                            "verification plan measures the error with the release firmware [VP §5])."))
        else:
            lines.append("No twin version and no measured error in the result: the twin's error was not measured.")
        if (twin or {}).get("verdict") == c.PASS and fid.get("verdict") != c.PASS:
            lines.append(f"**Note:** `twin.json` says PASS while the fidelity verdict is {text(fid.get('verdict'))}; "
                         "checks/README.md says `checks/twin.sh` is BLOCKED until `checks/fidelity.sh` passes. "
                         "Both are shown as their files say.")
        tv = obj((twin or {}).get("details")).get("twin_version")
        if tv and fd.get("twin_version") and tv != fd["twin_version"]:
            lines.append(f"**`checks/twin.sh` ran twin {code(tv)}, another version than the fidelity result.**")
    twin_lines, twin_mark = twin_library(twin, twinlib)
    lines += twin_lines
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
        lines.append(f"| `{name}` | **{text(res.get('verdict'))}**{twin_mark if name == 'twin' else ''} | "
                     f"{tier}{text(note)} | {text(res.get('summary', ''))} |")
    lines.append("")
    for name in ORDER:
        res = got.get(name)
        if res and res.get("verdict") != c.PASS and res.get("reasons"):
            rs = res["reasons"]
            lines += [f"Why `{name}` is {text(res.get('verdict'))}:", ""] + [f"- {text(x)}" for x in rs[:REASONS_SHOWN]]
            if len(rs) > REASONS_SHOWN:
                lines.append(f"- … {len(rs) - REASONS_SHOWN} more in `{name}.json`")
            lines.append("")

    quotes = tier_quotes()
    lines += ["## What each tier cannot show", ""] + [f"- **{t}**: {quotes[t]}" for t in TIERS] + [""]
    lines += sbom_section(results, controller)
    lines += bench_section(actions, controller, commit)
    lines += ["## Integrity", "",
              f"{len(found['verified'])} file(s) of this results directory have the SHA-256 their result recorded."]
    if found["absent"]:
        lines += ["Recorded but not in this results directory (not checked, not evidence):", ""]
        lines += [f"- `{text(rel)} ({check}.json, {text(key)})`" for rel, check, key in found["absent"]]
    if found["outside"]:
        lines += ["", "Recorded outside this results directory, not read here (the check that recorded each judged "
                  "it):", ""]
        lines += [f"- `{check}.json` {code(key)}: {code(path)}" for check, key, path in found["outside"]]
    lines.append("")
    return "\n".join(lines)


def remove(path):
    """Removes a file or a link at *path* (never what a link points to); a directory is left, and fails the write."""
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()


def generate(results, actions_path=None, out=None):
    """Writes the page; → its path. Refused or c.Usage when it cannot, with no page left at *out*."""
    raw = pathlib.Path(results)
    if raw.is_symlink():
        raise Refused(f"{raw} is a symbolic link; give the results directory itself")
    if not raw.is_dir():
        raise c.Usage(f"{raw} is not a directory")
    results = guarded(raw)
    out = pathlib.Path(out) if out else results / "evidence.md"
    tmp = out.with_name(out.name + ".tmp")
    # Before anything is read: a page left from before would read as this directory's whatever happens next. A check
    # of the same rerun can write this folder, so a link at either name is removed, not followed.
    remove(out)
    remove(tmp)
    try:
        if (results / "artifacts").is_symlink():
            raise Refused("artifacts/ is a symbolic link; the page reads only the results' own files")
        got = {name: res for name in ORDER if (res := read_result(results, name)) is not None}
        commit = one_commit(got)
        found = integrity(results, got)
        actions = read_actions(pathlib.Path(actions_path) if actions_path else results / ACTIONS)
        text_ = page(results, got, actions, found, commit)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text_)
        os.replace(tmp, out)
    except (Refused, c.Usage):
        remove(tmp)
        raise
    except Exception as e:  # noqa: BLE001 - whatever else the files hold, they are not one rerun's evidence
        remove(tmp)
        raise Refused(f"the results cannot be shown ({type(e).__name__}: {text(e)[:200]})") from e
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
