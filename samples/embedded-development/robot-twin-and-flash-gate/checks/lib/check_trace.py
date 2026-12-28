#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/trace.sh: the frozen requirement and tests, and what cites what [TR §1.6, §4.1, §4.2].

Pass:
- the requirement, the fact files and the push and drive tests are frozen: `checks/frozen.json` records a person's
  approval and the SHA-256 of the files `limits.json` lists and of every file under its frozen folders
  (`knowledge/facts/`, `knowledge/tests/`), and each still has it [TR §4.2]. Not frozen yet, or a value or a text
  still *to be set* or *to be confirmed*: BLOCKED. After the freeze, a file under those folders added, removed or
  changed, or a listed file changed: FAIL, whoever changed it (HL-8). A fact ID defined twice: FAIL;
- every acceptance criterion cites a fact entry that exists, and the fall, stable, push point (envelope and profile),
  battery and every pass threshold of the push tests and the drive tests is a `{fact: …}` reference to one, not a
  number of its own [TR §4.1];
- every `#define` of the project's `src/limits.h` names the fact it implements or says "design choice" [TR §1.6];
- every hazard of the hazard log is verified by a check that exists in `checks/` or by one of the gates of the
  scenario page, section 3;
- the twin's parameters, once the twin exists (build plan item 3), cite fact entries that exist: the fact IDs its
  model (`twin/model/*.xml`) names and those its harness (`twin/harness/*.py`) reads as `facts["…"]`;
- "fall" means the same everywhere: the requirement's acceptance criteria, the push tests, the drive tests and, once the
  twin exists, its fall judging use one fall fact; the firmware's fall stop cites the fact the requirement's fall-stop
  criterion cites; every angle and hold stated with a fall fact is that fact's.
"""

import json
import os
import pathlib
import re
import sys

import common as c

# What the hazard log may name instead of a check: the gates of the scenario page, section 3, the guardrails of its
# section 4 and the bench tests of build plan item 4. Build plan items 4 and 6 build them.
GATES = ("the flash gate", "the bench tests of build plan item 4", "the self-test on the emulated board",
         "the `twin` server's read-only guardrail")
CHECK_NAME = re.compile(r"`checks/([\w-]+)\.sh`")
DEFINE = re.compile(r"^\s*#\s*define\s+(\w+)(?:\s+(.*?))?\s*(?:/\*(.*?)(?:\*/|$)|//(.*))?\s*$")
OPEN = re.compile(r"to be (set|confirmed)", re.I)
TEST_REFS = ("fall", "stable", "push_point", "battery")
DRIVE_TEST_REFS = ("fall", "stable", "envelope", "profile", "battery")


# A fall fact: an entry FALL-… with an angle and a hold (FALL-DEF of the requirement, FALL-STOP of the firmware).
FALL_ID = re.compile(r"\bFALL-[A-Z0-9-]*[A-Z0-9]\b")
FALL_WORD = re.compile(r"\bfall(?:s|ing)?\b(?!\s+stop)", re.I)
FALL_STOP_WORD = re.compile(r"\bfall stop\b", re.I)
ANGLE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:°|degrees?\b|deg\b)")
HOLD = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(ms|s)\b")
# "within 0.25 s of STABLE-DEF's 2.0 s": a tolerance round the named fact's own value, not a value of its own.
WITHIN = re.compile(r"\bwithin\s+$", re.I)
TOLERANCE_OF = re.compile(r"\s+of\s+[`*]*([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)[`*]*['’]s\s+"
                          r"(\d+(?:\.\d+)?)\s*(°|degrees?\b|deg\b|ms\b|s\b)")
# The unit of a #define of the fall stop, from its name: Q16.16 degrees [RB1-NOTES p.4 §3.2], loop cycles, time.
FALL_UNITS = {"_Q16": ("deg", 65536), "_DEG": ("deg", 1), "_TICKS": ("hold_s", None), "_MS": ("hold_s", 1000),
              "_US": ("hold_s", 1000000)}
# In the twin's code: a name about a fall (fall, n_fall, fall_ticks, FALL_DEG; not MODE_FALLEN), and the push tests'
# fall entry, which the twin's fall judging reads.
FALL_NAME = re.compile(r"(?:^|_)(?:fall|FALL)(?:_|$)")
# Any fact ID, to tell a statement that cites other facts too, and the value keys of its angles and holds.
ANY_FACT = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")
DEG_KEY = re.compile(r"^deg$|^deg_|_deg$")
SECONDS_KEY = {re.compile(r"^s$|_s$"): 1, re.compile(r"^ms$|_ms$"): 1000, re.compile(r"_us$"): 1000000}
NOT_SECONDS_KEY = re.compile(r"(?:^|_)(?:m|n|rad)_s$|dps$")
FALL_ENTRY = re.compile(r"""\[\s*["']fall["']\s*\]""")
# In the twin's code, a name about a tilt: tilt, pitch, theta, qpos (in degrees or radians).
TILT_NAME = re.compile(r"tilt|pitch|theta|qpos", re.I)
TWIN_TEXT = (".md", ".py", ".xml", ".yaml", ".yml")


def table_rows(md, first_col):
    """Rows of the Markdown tables whose first cell matches first_col, as lists of cells."""
    rows = []
    for line in md.splitlines():
        if line.startswith("|"):
            cells = [x.strip() for x in line.strip().strip("|").split("|")]
            if re.fullmatch(first_col, cells[0]):
                rows.append(cells)
    return rows


# Not frozen: the Finder's folder settings, which macOS writes into any folder a person opens (no check reads them).
UNFROZEN = (".DS_Store",)


def frozen_names(knowledge, frozen_files, folders):
    """The frozen files, relative to knowledge/: those limits.json lists and every file under its frozen folders, at
    any depth, hidden ones and symbolic links too (but .DS_Store)."""
    names = set(frozen_files)
    for folder in folders:
        base = pathlib.Path(knowledge) / folder
        if base.is_dir():
            names |= {p.relative_to(knowledge).as_posix() for p in base.rglob("*")
                      if (p.is_symlink() or p.is_file()) and p.name not in UNFROZEN}
    return sorted(names)


def frozen_problems(knowledge, record_path, frozen_files, facts, folders=None):
    """(blocked reasons, fail reasons) for the freeze of the requirement, the facts and the tests. The record must give
    the SHA-256 of every file under the frozen folders (limits.json's frozen_folders unless given) and of each listed
    file; after the freeze, a file under a frozen folder that it does not record was added, one it records that is not
    there was removed, and one with another SHA-256 was changed: each a FAIL."""
    knowledge = pathlib.Path(knowledge)
    if folders is None:
        folders = c.limits().get("frozen_folders") or []
    if not record_path.is_file():
        return ["the requirement and the push tests are not frozen yet: no checks/frozen.json [TR §4.2]"], []
    try:
        rec = json.loads(record_path.read_text())
    except ValueError:
        rec = None
    approved = rec.get("approved") if isinstance(rec, dict) else None
    if not isinstance(rec, dict) or rec.get("status") != "frozen" or not isinstance(approved, dict) or \
            not approved.get("by") or not approved.get("at") or not isinstance(rec.get("files"), dict):
        # Not an approved freeze: nothing to compare the files with yet.
        return ["checks/frozen.json is not an approved freeze (status frozen, approved by and at, files)"], []
    blocked, failed = [], []
    files = rec["files"]
    under = tuple(f.rstrip("/") + "/" for f in folders)
    names = frozen_names(knowledge, frozen_files, folders)
    for name in names:
        want = files.get(name)
        path = knowledge / name
        if not want and name.startswith(under):
            failed.append(f"{name} is not in checks/frozen.json: a file added under a frozen folder after the freeze "
                          f"is a change to the requirement, approved by a person [TR §4.2]")
        elif not want:
            blocked.append(f"checks/frozen.json does not record {name}")
        elif not os.path.lexists(path):
            failed.append(f"{name} was frozen and is no longer there; removing a frozen file is a change to the "
                          f"requirement, approved by a person [TR §4.2]")
        elif path.is_symlink() or not path.is_file() or c.sha256(path) != want:
            failed.append(f"{name} changed after it was frozen; a change to it is a change to the requirement, "
                          f"approved by a person [TR §4.2]")
    for name in sorted(set(files) - set(names)):
        if name.startswith(under):
            failed.append(f"{name} was frozen and is no longer there; removing a frozen file is a change to the "
                          f"requirement, approved by a person [TR §4.2]")
        else:
            blocked.append(f"checks/frozen.json records {name}, which is not a frozen file (limits.json)")
    for fid, entry in facts.items():
        if has_null(entry.get("values") or {}) or OPEN.search(entry.get("statement", "")):
            blocked.append(f"fact {fid} is still to be set or to be confirmed")
    for name in ("requirement.md", "tests/push-tests.yaml"):
        path = knowledge / name
        if path.is_file() and OPEN.search(path.read_text()):
            blocked.append(f"{name} still has a value to be set or to be confirmed")
    return blocked, failed


def duplicate_fact_problems(facts_dir):
    """A fact ID defined twice, in one fact file or in two: the checks would read one of them and not say which."""
    import yaml

    where = {}
    for path in sorted(pathlib.Path(facts_dir).rglob("*")):
        if path.suffix not in (".yaml", ".yml") or not path.is_file():
            continue
        try:
            entries = (yaml.safe_load(path.read_text()) or {}).get("facts") or []
        except (yaml.YAMLError, AttributeError):
            continue
        for e in entries:
            if isinstance(e, dict) and isinstance(e.get("id"), str):
                where.setdefault(e["id"], []).append(path.relative_to(pathlib.Path(facts_dir).parent).as_posix())
    return [f"fact {fid} is defined {len(files)} times ({', '.join(files)}); each fact has one entry"
            for fid, files in sorted(where.items()) if len(files) > 1]


def has_null(v):
    if v is None:
        return True
    if isinstance(v, dict):
        return any(has_null(x) for x in v.values())
    if isinstance(v, list):
        return any(has_null(x) for x in v)
    return False


def requirement_problems(requirement, facts):
    problems = []
    rows = table_rows(requirement, r"AC-\d+")
    if not rows:
        problems.append("requirement.md has no acceptance criteria (AC-n)")
    for cells in rows:
        cited = re.findall(r"`([A-Z][A-Z0-9-]+)`", cells[-1])
        if not cited:
            problems.append(f"requirement.md {cells[0]} cites no fact entry [TR §4.1]")
        problems += [f"requirement.md {cells[0]} cites {f}, which is not a fact entry" for f in cited
                     if f not in facts]
    return problems


def push_test_problems(tests_text, facts, name="push-tests.yaml", keys=TEST_REFS):
    import yaml

    tests = yaml.safe_load(tests_text) or {}
    problems = []
    refs = [(k, tests.get(k)) for k in keys] + [(f"pass.{k}", v) for k, v in (tests.get("pass") or {}).items()]
    if not tests.get("pass"):
        problems.append(f"tests/{name} has no pass thresholds")
    for key, v in refs:
        if not isinstance(v, dict) or set(v) != {"fact"}:
            problems.append(f"tests/{name} {key}: must be a {{fact: …}} reference, not {v!r} [TR §4.1]")
        elif v["fact"] not in facts:
            problems.append(f"tests/{name} {key} cites {v['fact']}, which is not a fact entry")
    return problems


def limit_defines(limits_h):
    """(name, value, comment) of each #define of src/limits.h with a value, but the include guard."""
    lines = limits_h.splitlines()
    for i, line in enumerate(lines):
        m = DEFINE.match(line)
        if not m or not m.group(2) or m.group(1).endswith("_H"):
            continue
        comment = m.group(3) or m.group(4) or ""
        # Without its own comment, a #define takes the block comment above it, or above the group of #defines
        # it belongs to.
        if not comment.strip():
            j = i - 1
            while j >= 0 and DEFINE.match(lines[j]) and not (DEFINE.match(lines[j]).group(3) or
                                                             DEFINE.match(lines[j]).group(4)):
                j -= 1
            if j >= 0 and lines[j].strip().endswith("*/"):
                end = j
                while j >= 0 and "/*" not in lines[j]:
                    j -= 1
                comment = " ".join(lines[j:end + 1])
        yield m.group(1), m.group(2), comment


def limits_problems(limits_h, facts):
    problems, n = [], 0
    for name, _, comment in limit_defines(limits_h):
        n += 1
        cited = [f for f in c.FACT_ID.findall(comment) if f in facts]  # single words too: TELEMETRY, LINK
        unknown = [f for f in re.findall(r"\b[A-Z][A-Z0-9]+-[A-Z0-9-]+\b", comment)
                   if f not in facts and not f.startswith(("RB1-", "REQ-", "TR-", "HL-", "AC-"))]
        if unknown:
            problems.append(f"src/limits.h {name}: cites {', '.join(unknown)}, not a fact entry")
        if not cited and not c.DESIGN_CHOICE.search(comment):
            problems.append(f"src/limits.h {name}: names no fact entry and does not say \"design choice\" "
                            f"[TR §1.6]")
    return problems, n


def fall_facts(facts):
    """Fact ID -> values of the fall facts: an entry FALL-… with an angle (deg) and a hold (hold_s)."""
    return {f: e.get("values") or {} for f, e in facts.items()
            if FALL_ID.fullmatch(f) and {"deg", "hold_s"} <= set(e.get("values") or {})}


def statements(text, markdown):
    """The statements of a text: in Markdown each table row and heading, and each sentence of a paragraph; in other
    files each line."""
    if not markdown:
        return text.splitlines()
    out, para = [], []
    for line in text.splitlines() + [""]:
        s = line.strip().lstrip("> ").strip()
        if s and not s.startswith(("|", "#")):
            para.append(s)
            continue
        if para:
            out += re.split(r"(?<=[.!?])\s+(?=[A-Z`*(\[])", " ".join(para))
            para = []
        if s:
            out.append(s)
    return out


def fact_numbers(fids, facts):
    """{"deg": angles, "hold_s": times in s} the given facts' values state."""
    out = {"deg": set(), "hold_s": set()}
    for f in fids:
        for k, v in ((facts.get(f) or {}).get("values") or {}).items():
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                continue
            if DEG_KEY.search(k):
                out["deg"].add(float(v))
            elif not NOT_SECONDS_KEY.search(k):
                out["hold_s"] |= {v / scale for r, scale in SECONDS_KEY.items() if r.search(k)}
    return out


def stated_fall_values(text, where, falls, facts, markdown, need_citation):
    """An angle or a hold stated with a fall fact must be that fact's. Each number belongs to the next fall fact
    cited after it in its statement, or else to the last one before it. In a statement that cites other facts too, a
    number that one of those facts states (a drive criterion's 15° tilt limit of DRIVE-TILT, its 6 s of DRIVE-PROFILE)
    is that fact's, and so is a tolerance written "within X of" such a fact's own value; every other angle
    and hold is compared with the fall fact. With need_citation, a statement about a fall that gives an angle or a
    hold and cites no fact must cite a fall fact."""
    problems = []
    for s in statements(text, markdown):
        others = fact_numbers({f for f in ANY_FACT.findall(s) if f not in falls and f in facts}, facts)
        cites = [(m.start(), m.group(0)) for m in FALL_ID.finditer(s) if m.group(0) in falls]
        numbers = [(m.start(), m.end(), "deg", float(m.group(1)), f"{m.group(1)}°") for m in ANGLE.finditer(s)]
        numbers += [(m.start(), m.end(), "hold_s", float(m.group(1)) / (1000 if m.group(2) == "ms" else 1),
                     f"{m.group(1)} {m.group(2)}") for m in HOLD.finditer(s)]
        if not cites:
            if need_citation and numbers and (FALL_WORD.search(s) or FALL_STOP_WORD.search(s)):
                problems.append(f"{where}: \"{s[:80]}\" gives a fall's angle or hold without citing a fall fact "
                                f"({', '.join(sorted(falls))})")
            continue
        for pos, end, key, value, shown in numbers:
            if any(abs(value - x) <= 1e-9 for x in others[key]):
                continue
            of = TOLERANCE_OF.match(s, end)
            if of and of.group(1) not in falls and WITHIN.search(s[:pos]):
                named = float(of.group(2)) / (1000 if of.group(3) == "ms" else 1)
                unit = "hold_s" if of.group(3) in ("ms", "s") else "deg"
                if unit == key and value < named and named in fact_numbers({of.group(1)}, facts)[key]:
                    continue
            fid = next((f for p, f in cites if p > pos), cites[-1][1])
            if abs(value - falls[fid][key]) > 1e-9:
                want = f"{falls[fid][key]}°" if key == "deg" else f"{falls[fid][key]} s"
                problems.append(f"{where}: {shown} with {fid}, which says {want}: \"{s[:80]}\"")
    return problems


def define_value(text):
    """The integer value of a #define such as 3932160, (60), -5 or 60u, or None."""
    m = re.fullmatch(r"\(?\s*(-?\s*\d+)[uUlL]*\s*\)?", (text or "").strip())
    return int(m.group(1).replace(" ", "")) if m else None


def twin_own_numbers(text):
    """(line, number) of the numbers of the twin's own in its fall judging, in Python code (strings and comments are
    not code): on a line that names a fall (fall, n_fall, fall_ticks, FALL_DEG; not MODE_FALLEN), every number but 0,
    1 and the digits of round(); on a line that names a tilt (tilt, pitch, theta, qpos), a number something is
    compared with. A name the file sets to a number alone (`lim = 60.0`) counts as that number where it is compared."""
    import io
    import tokenize

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return [(0, "the file cannot be read as Python")]
    by_line = {}
    for t in tokens:
        if t.type not in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
            by_line.setdefault(t.start[0], []).append(t)
    numbered = {}  # name -> the number a statement of the file sets it to: `lim = 60.0`, `lim: float = (-60)`
    skip = ("(", ")", "+", "-")
    for line in by_line.values():
        for i, t in enumerate(line):
            if t.type != tokenize.NAME or i + 1 >= len(line):
                continue
            j = i + 1
            if line[j].string == ":" and j + 2 < len(line) and line[j + 1].type == tokenize.NAME:
                j += 2  # an annotation
            if i != 0 or line[j].string != "=":  # a statement, not a keyword argument or a parameter's default
                continue
            rest = line[j + 1:]
            k = next((m for m, x in enumerate(rest) if x.string not in skip), None)
            if k is None or rest[k].type != tokenize.NUMBER or \
                    (k + 1 < len(rest) and rest[k + 1].string not in (")", ",", ":")):
                continue
            try:
                numbered[t.string] = (-1 if "-" in [x.string for x in rest[:k]] else 1) * \
                    float(rest[k].string.replace("_", ""))
            except ValueError:
                pass
    found = []
    for n, line in sorted(by_line.items()):
        names = [t.string for t in line if t.type == tokenize.NAME]
        about_fall = any(FALL_NAME.search(x) for x in names)
        about_tilt = any(TILT_NAME.search(x) for x in names)
        calls = []  # for each open bracket, the name of the function it calls
        for i, t in enumerate(line):
            prev = line[i - 1] if i else None
            if t.type == tokenize.OP and t.string in "([{":
                calls.append(prev.string if t.string == "(" and prev is not None and prev.type == tokenize.NAME
                             else None)
            elif t.type == tokenize.OP and t.string in ")]}":
                calls = calls[:-1]
            elif t.type == tokenize.NUMBER:
                try:
                    v = float(t.string.replace("_", ""))
                except ValueError:
                    continue
                rounding = calls and calls[-1] == "round" and prev is not None and prev.string == ","
                j = i - 1
                while j >= 0 and line[j].string in skip:  # a sign or brackets between: `> -(0.785)`
                    j -= 1
                compared = j >= 0 and line[j].string in ("<", ">", "<=", ">=")
                if (about_fall and v not in (0, 1) and not rounding) or ((about_tilt or about_fall) and compared
                                                                         and v != 0):
                    found.append((n, ("-" if prev is not None and prev.string == "-" else "") + t.string))
            elif t.type == tokenize.NAME and numbered.get(t.string, 0) != 0 and (about_tilt or about_fall):
                j, k = i - 1, i + 1
                while j >= 0 and line[j].string in skip:
                    j -= 1
                while k < len(line) and line[k].string == ")":
                    k += 1
                compared = (j >= 0 and line[j].string in ("<", ">", "<=", ">=")) or \
                    (k < len(line) and line[k].string in ("<", ">", "<=", ">="))
                if compared and not (prev is not None and prev.string == "."):
                    found.append((n, f"{t.string} = {numbered[t.string]:g}"))
    return found


def fall_problems(requirement, tests_text, limits_h, facts, twin_dir=None, drive_text=None):
    """"Fall" means one angle and one hold in the requirement, the push and drive tests, the firmware's fall stop and
    the twin; a mismatch is resolved in the requirement. Returns (problems, details)."""
    import yaml

    falls = fall_facts(facts)
    problems, details = [], {}
    if not falls:
        return ["no fall fact (FALL-… with deg and hold_s) in the knowledge's fact files"], details
    # The requirement: the fact its criteria judge a fall by, and the facts its fall-stop criteria cite.
    judged, stop = {}, set()
    for cells in table_rows(requirement, r"AC-\d+"):
        text = " ".join(cells[1:-1])
        cited = {f for f in re.findall(r"`([A-Z][A-Z0-9-]+)`", cells[-1]) if f in falls}
        if FALL_STOP_WORD.search(text):
            stop |= cited
            if not cited:
                problems.append(f"requirement.md {cells[0]} is about the fall stop and cites no fall fact")
        if FALL_WORD.search(text):
            if not cited:
                problems.append(f"requirement.md {cells[0]} judges a fall and cites no fall fact "
                                f"({', '.join(sorted(falls))})")
            for f in cited:
                judged.setdefault(f, []).append(cells[0])
    if len(judged) > 1:
        problems.append("requirement.md judges a fall by more than one fact: " +
                        "; ".join(f"{f} in {', '.join(acs)}" for f, acs in sorted(judged.items())))
    elif not judged:
        problems.append("no acceptance criterion of requirement.md says by which fall fact a fall is judged")
    problems += stated_fall_values(requirement, "requirement.md", falls, facts, True, True)
    fall = next(iter(judged)) if len(judged) == 1 else None
    details["requirement"] = fall
    # The push tests, and the drive tests where there are some, judge a fall by the requirement's fact.
    for name, text in (("push-tests.yaml", tests_text), ("drive-tests.yaml", drive_text)):
        if text is None:
            continue
        tests = yaml.safe_load(text) or {}
        for key, v in (("fall", tests.get("fall")), ("pass.no_fall", (tests.get("pass") or {}).get("no_fall"))):
            got = v.get("fact") if isinstance(v, dict) else None
            if v is None:
                problems.append(f"tests/{name} has no {key}; it judges a fall by the requirement's fall fact")
            elif fall and got != fall:
                problems.append(f"tests/{name} {key} cites {got}; the requirement judges a fall by {fall}")
    # The firmware's fall stop: the fact the requirement's fall-stop criterion cites, with that fact's values.
    loop_ms = ((facts.get("LOOP-PERIOD") or {}).get("values") or {}).get("ms")
    kinds, cited_fw = set(), set()
    for name, value, comment in limit_defines(limits_h):
        cited = sorted({f for f in FALL_ID.findall(comment) if f in falls})
        if not cited:
            continue
        cited_fw |= set(cited)
        unit = next((u for u in FALL_UNITS if name.endswith(u)), None)
        v = define_value(value)
        if len(cited) > 1 or unit is None or v is None:
            problems.append(f"src/limits.h {name} cites {', '.join(cited)}, but the check cannot compare it: it "
                            f"needs one fall fact, an integer value and a name ending in {', '.join(FALL_UNITS)}")
            continue
        key, scale = FALL_UNITS[unit]
        if scale is None:
            if not loop_ms:
                problems.append(f"src/limits.h {name}: no LOOP-PERIOD fact to turn {cited[0]}'s hold into cycles")
                continue
            scale = 1000 / loop_ms
        kinds.add(key)
        want = falls[cited[0]][key] * scale
        if abs(v - want) > 1e-6 * max(1, abs(want)):
            problems.append(f"src/limits.h {name} is {v}, but {cited[0]} gives {want:.10g} "
                            f"({falls[cited[0]][key]} {'deg' if key == 'deg' else 's'})")
    if kinds != {"deg", "hold_s"}:
        problems.append("src/limits.h: the firmware's fall stop needs an angle and a hold, each citing its fall fact "
                        f"(found: {', '.join(sorted(kinds)) or 'neither'})")
    if stop and cited_fw and cited_fw != stop:
        problems.append(f"src/limits.h: the fall stop cites {', '.join(sorted(cited_fw))}; the requirement's "
                        f"fall-stop criterion cites {', '.join(sorted(stop))}")
    details["firmware"] = sorted(cited_fw)
    # The twin, once build plan item 3 adds it: it judges a fall by the push tests' fall entry, with no number of
    # its own, and what it states with a fall fact is that fact's.
    if twin_dir is None or not pathlib.Path(twin_dir).is_dir():
        details["twin"] = "no twin/ in this checkout; its fall judging is checked once build plan item 3 adds it"
        return problems, details
    twin_dir = pathlib.Path(twin_dir)
    reads_fall = False
    for path in sorted(twin_dir.rglob("*")):
        if path.suffix not in TWIN_TEXT or not path.is_file():
            continue
        rel = f"twin/{path.relative_to(twin_dir).as_posix()}"
        text = path.read_text(errors="replace")
        problems += stated_fall_values(text, rel, falls, facts, path.suffix == ".md", False)
        if path.suffix != ".py" or path.relative_to(twin_dir).parts[0] != "harness":
            continue
        reads_fall |= any(FALL_ENTRY.search(line.split("#", 1)[0]) for line in text.splitlines())
        for n, number in twin_own_numbers(text):
            problems.append(f"{rel}:{n}: a number of the twin's own ({number}) where it judges a tilt or a fall; "
                            f"the twin judges a fall by the push tests' fall entry")
    if not reads_fall:
        problems.append("twin/harness/: no code reads the push tests' fall entry ([\"fall\"]); the twin judges a "
                        "fall by the fact the push tests cite")
    details["twin"] = "checked"
    return problems, details


# In the twin's model, a fact ID; not a document, a licence or a digest that looks like one.
NOT_FACT = re.compile(r"^(?:RB1-|REQ-|TR-|HL-|AC-|PT-|DT-|SHA-|MIT-|RB-\d)")
FACTS_READ = re.compile(r"""\bfacts\s*\[\s*["']([A-Za-z0-9-]+)["']\s*\]""")


def twin_parameter_problems(twin_dir, facts):
    """(problems, details) of the twin's parameters: every fact ID its model names (twin/model/*.xml, in the comments
    that give each value its source) and every fact its harness reads (twin/harness/*.py, facts["…"]) is a fact entry;
    and, for a twin with a parameter file (twin/params.yaml), each `fact: …` of it. The values themselves are compared
    with the facts by the twin's own tests (twin/tests/test_model.py)."""
    twin_dir = pathlib.Path(twin_dir)
    if not twin_dir.is_dir():
        return [], "no twin in this release (build plan item 3)"
    problems, cited = [], 0
    files = sorted((twin_dir / "model").glob("*.xml")) + sorted((twin_dir / "harness").glob("*.py"))
    if (twin_dir / "params.yaml").is_file():
        files.append(twin_dir / "params.yaml")
    if not any(f.suffix == ".xml" for f in files) and not (twin_dir / "params.yaml").is_file():
        problems.append("twin/: no model (twin/model/*.xml) whose parameters cite fact entries")
    for path in files:
        text = path.read_text(errors="replace")
        if path.suffix == ".xml":
            ids = [f for f in ANY_FACT.findall(text) if not NOT_FACT.match(f)]
        elif path.suffix == ".py":
            ids = FACTS_READ.findall(text)
        else:
            ids = re.findall(r"fact: ([A-Z][A-Z0-9-]+)", text)
        cited += len(ids)
        rel = f"twin/{path.relative_to(twin_dir).as_posix()}"
        problems += [f"{rel} cites {f}, which is not a fact entry" for f in sorted(set(ids)) if f not in facts]
    return problems, f"checked: {cited} citations in {len(files)} files"


def hazard_problems(hazards, checks_dir):
    problems = []
    rows = table_rows(hazards, r"HL-\d+")
    if not rows:
        problems.append("hazard-log.md has no hazards")
    for cells in rows:
        verified = cells[-1]
        names = CHECK_NAME.findall(verified)
        for name in names:
            if not (checks_dir / f"{name}.sh").is_file():
                problems.append(f"{cells[0]} is verified by checks/{name}.sh, which does not exist")
        if not names and not any(g in verified.lower() for g in GATES):
            problems.append(f"{cells[0]} names neither a check nor a gate of the scenario page: {verified}")
    return problems, len(rows)


def body(args, r):
    lim = c.limits()
    project = pathlib.Path(args.project).resolve()
    commit, why = c.judged_project(project, args.local)
    if why:
        r.reason(why)
        return c.BLOCKED, "cannot judge the tree"
    r.data["commit"], r.data["local"] = commit, args.local
    tree = c.materialize(project, args.local, pathlib.Path(args.results).resolve() / "work" / "trace" / "tree")
    k = c.KNOWLEDGE_DIR
    facts = c.facts()
    frozen = frozen_names(k, lim["frozen_files"], lim["frozen_folders"])
    for name in frozen:
        r.input(name, k / name)
    fails = requirement_problems((k / "requirement.md").read_text(), facts)
    fails += duplicate_fact_problems(k / "facts")
    fails += push_test_problems((k / "tests" / "push-tests.yaml").read_text(), facts)
    if (k / "tests" / "drive-tests.yaml").is_file():
        fails += push_test_problems((k / "tests" / "drive-tests.yaml").read_text(), facts, "drive-tests.yaml",
                                    DRIVE_TEST_REFS)
    limits_h = (tree / "src" / "limits.h").read_text()
    lp, n_limits = limits_problems(limits_h, facts)
    hp, n_hazards = hazard_problems((k / "hazard-log.md").read_text(), c.CHECKS_DIR)
    drive = k / "tests" / "drive-tests.yaml"
    fp, r.data["details"]["fall"] = fall_problems((k / "requirement.md").read_text(),
                                                  (k / "tests" / "push-tests.yaml").read_text(), limits_h, facts,
                                                  c.SAMPLE_DIR / "twin", drive.read_text() if drive.is_file() else None)
    fails += lp + hp + fp
    tp, r.data["details"]["twin_parameters"] = twin_parameter_problems(c.SAMPLE_DIR / "twin", facts)
    fails += tp
    blocked, frozen_fails = frozen_problems(k, c.CHECKS_DIR / "frozen.json", lim["frozen_files"], facts,
                                            lim["frozen_folders"])
    r.data["details"]["frozen_files"] = len(frozen)
    fails += frozen_fails
    r.data["details"].update({"facts": len(facts), "limits": n_limits, "hazards": n_hazards})
    for p in fails + blocked:
        r.reason(p)
    if fails:
        return c.FAIL, "a citation is missing or a frozen file changed"
    if blocked:
        return c.BLOCKED, "the citations hold; the requirement is not frozen yet"
    return c.PASS, f"{len(facts)} facts, {n_limits} limits, {n_hazards} hazards traced; the requirement is frozen"


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("trace", "n/a", add_args, body))
