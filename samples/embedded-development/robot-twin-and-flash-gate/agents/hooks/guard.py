#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The bypass hook: a Kiro `preToolUse` hook that refuses the tool calls an agent of this sample has no business making.

Defence in depth, not the boundary (scenario README, "Around the servers"): the MCP servers are the only path meant to
work, and a real team's build server holds no target key, no Docker access and no push credentials. This hook makes
the other paths fail too, as far as a check on the command text can. Command patterns are easy to get around, for
example by writing a script and running it; `GETS_THROUGH` in test_guard.py records the ones known to get through.

Kiro passes the call as JSON on stdin (`tool_name`, `tool_input`); exit status 2 refuses it and stderr goes to the
agent, 0 lets it run. Refused:

- shell commands that reach the emulated board or the bench without the app or the `robot` server (D8 in
  docs/kiro-crew-app.md): Docker (every `docker*` command), Podman, nerdctl, a container runtime's socket, the bench's
  own tools (`bench/console.py`, `bench/lib/gate.py`, `bench/board/board.py`), QEMU (`qemu-system-*`), `imgtool`
  (signing), SSH, SCP, SFTP, rsync, netcat, socat or telnet to loopback, and anything naming the bench's images;
- shell commands and file writes that touch the bench state (`$RB1_BENCH_STATE`, default `~/.rb1-bench`), the bench's
  files (`~/workplace/robot-bench`: the test key, the flash file, the bootloader), the scenario's `rehearsal/`,
  which no role reads, or the results of the Kiro Crew app's runs (`~/workplace/rb1-team/runs/<run>/results/`);
- file writes under this scenario folder's `checks/` (the freeze record `frozen.json` and `limits.json` included),
  `knowledge/` and `twin/`, which nobody in a run changes (D3), and shell commands that name those folders of the
  scenario folder or the files `frozen.json` and `limits.json` anywhere. The knowledge copy the roles read
  (`~/workplace/rb1/`) and a run's own worktree are not under them;
- `git checkout`, `switch`, `restore`, `reset`, `stash` and `clean` (but `clean -n`) in this scenario folder's
  repository (by `-C`, `cd`, `env -C`, `sudo -D` or the session's folder, or in a folder the hook cannot resolve) on
  those folders, with no paths after `--`, which puts back the whole work tree, with paths from a file, or with paths
  matched without case;
- `git push` (also `send-pack`, `http-push`, `hub push`) and history rewrites: `rebase`, `reset --hard`,
  `filter-branch`, `filter-repo`, `update-ref`, `commit --amend`, `branch -D/-f`, `checkout -B`, `switch -C`,
  `tag -f/-d`, `reflog expire`, `gc --prune`, and aliases, hooks or remote URLs set with `git config` or `git -c`;
  with options before the subcommand (`git -C <dir> push`), behind `env`, `sudo`, `command`, `exec`, `xargs`,
  `sh -c`, `eval`, `find -exec`, `submodule foreach` and the like, in command substitutions and compound commands.

The command line is split at unquoted operators, so a commit message that mentions `git push` is no reason to
refuse. Anything else runs. Input the hook cannot read, and a tool it does not know, are refused (fail closed).
"""

import json
import os
import re
import shlex
import sys

# The bench's container images, as names (rb1-board runs QEMU and imgtool; bench/README.md).
BENCH_NAMES = re.compile(r"(?<![\w./-])(rb1-board[\w-]*)(?![\w-])")
SOCKETS = ("docker.sock", "podman.sock", "containerd.sock")
TARGET_PORT = "2222"  # kept from the in-vehicle hook: this board opens no TCP port (D1), its sockets are files
CONTAINER_TOOLS = ("docker", "podman", "nerdctl", "ctr", "crictl")  # and every docker-* command
GIT_LIKE = ("git", "hub")
NET_TOOLS = ("ssh", "scp", "sftp", "rsync", "nc", "ncat", "netcat", "socat", "telnet")
BENCH_SCRIPTS = re.compile(r"(^|/)(console\.py|gate\.py|board\.py|imgtool)$")
QEMU = re.compile(r"^qemu-system-")
# Words that run the rest of the line as a command.
WRAPPERS = ("{", "}", "!", "if", "then", "else", "elif", "do", "while", "until",  # shell words before a command
            "env", "sudo", "doas", "command", "builtin", "exec", "nohup", "nice", "ionice", "time", "timeout",
            "stdbuf", "setsid", "xargs", "chronic", "unbuffer", "flock", "watch")
CONFIG_KEYS = (r"(alias\.|include(if)?\.|core\.(hookspath|sshcommand|gitproxy)|url\.|"
               r"remote\.[^=]*\.(url|pushurl|receivepack))")
SHELLS = ("sh", "bash", "dash", "zsh", "ksh", "fish", "busybox")
GIT_GLOBAL_WITH_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env",
                         "--attr-source", "--super-prefix", "--list-cmds")
OPERATORS = set(";&|()<>`\n")
MAX_DEPTH, MAX_COMMAND, MAX_SUBSTITUTIONS = 8, 64 * 1024, 64


def home():
    return os.path.expanduser("~")


# this scenario folder: the hook runs in place from <scenario>/agents/hooks/ (agents/kiro-crew/make_templates.py)
SCENARIO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
FROZEN = ("checks", "knowledge", "twin")  # D3: nobody in a run changes them; the checks and the freeze read them
FROZEN_NAMES = re.compile(r"(^|[^\w.-])(frozen|limits)\.json\b")
# git subcommands that put files of the work tree back from git (#83 review: `git -C <scenario> checkout -- knowledge`),
# or remove them (`clean`: checks/frozen.json is not tracked)
GIT_RESTORING = ("checkout", "switch", "restore", "reset", "stash", "clean")


def repo_top(path):
    """The nearest folder at or above *path* with a `.git` (a folder, or a worktree's file); *path* if there is none."""
    p = path
    while not os.path.exists(os.path.join(p, ".git")):
        if os.path.dirname(p) == p:
            return path
        p = os.path.dirname(p)
    return p


SCENARIO_REPO = repo_top(SCENARIO)


def inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


# A folder the hook cannot resolve (#83 review, 12-27, must-fix 2); a NUL is in no real path.
UNRESOLVED = "\0unresolved"


def folder_of(cwd, to):
    """The folder `cd to`, `git -C to`, `env -C to` or `sudo -D to` reaches from `cwd`. `~+` is the current folder in
    bash and zsh; `~-`, the folder before, is not followed, like `cd -`.

    UNRESOLVED when the folder may be the scenario's repository and the hook cannot tell: `to` has `$`, a backtick,
    `{` or `\\` (it can expand to any folder, an absolute one too), or a glob (`*?[`) and either the folder before
    the glob is in the scenario's repository or above it, or a `..` follows the glob; or `to` is relative and `cwd`
    is UNRESOLVED. A glob that can only match folders outside the repository is kept in the name, so a later
    `cd ..` comes back to the folder before it (a glob does not match `/`).
    shortcut: a glob outside the repository that matches a link into it is not followed."""
    if any(ch in to for ch in "$`{\\"):
        return UNRESOLVED
    to = "." + to[2:] if to == "~+" or to.startswith("~+/") else os.path.expanduser(to)
    if cwd == UNRESOLVED and not os.path.isabs(to):
        return UNRESOLVED
    full = os.path.join(cwd, to)
    k = next((j for j, ch in enumerate(to) if ch in "*?["), None)
    if k is not None:
        before = os.path.realpath(os.path.dirname(os.path.join(cwd, to[:k])) or "/")
        if ".." in to[k:].split("/") or inside(before, SCENARIO_REPO) or inside(SCENARIO_REPO, before):
            return UNRESOLVED
    return full


def protected_paths():
    state = os.environ.get("RB1_BENCH_STATE") or os.path.join(home(), ".rb1-bench")
    bench = os.path.join(home(), "workplace", "robot-bench")
    runs = os.path.join(home(), "workplace", "rb1-team", "runs")
    return [os.path.normpath(state), os.path.normpath(bench)], os.path.normpath(runs)


def refuse(why):
    print(f"refused by the sample's bypass hook (agents/hooks/guard.py): {why}. The app runs the checks, the twin "
          "and the bench, and a person approves at the board or the operator console: hand back to them.",
          file=sys.stderr)
    return 2


def segments(command):
    """The simple commands of a command line, as lists of words: split at unquoted ; & | ( ) < > and newlines, with
    quotes and backslashes resolved as the shell would, as far as shlex can. An unbalanced quote falls back to a
    split that ignores quotes, which errs on the side of refusing."""
    command = command.replace("\\\n", "")  # a line continuation joins the words around it, as in the shell
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>`\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    out, cur, redirect = [], [], False
    try:
        for tok in lex:
            if not (tok and set(tok) <= OPERATORS):
                if redirect:  # the target of a redirection, not a word of the command
                    redirect = False
                else:
                    cur.append(tok)
                continue
            # shlex merges neighbouring operators (`;>`, `&&>`, `|>`): a control part, then maybe a redirection
            m = re.match(r"((?:&&|\|\||;|\||&(?!>)|\(|\)|`|\n)*)(.*)", tok, re.S)
            control, rest = m.group(1), m.group(2)
            if control or rest.endswith("("):  # also <( and >(: process substitution starts a command
                out.append(cur)
                cur, redirect = [], False
            if rest and not rest.endswith("(") and ("<" in rest or ">" in rest):
                if cur and re.fullmatch(r"\d+", cur[-1]):  # 2>/dev/null: the fd belongs to the redirection
                    cur.pop()
                redirect = True  # the next word is its target (a file, or an fd after >& and <&)
    except ValueError:
        raw = re.sub(r"[\"'\\]", "", command)
        return [seg.split() for seg in re.split(r"[;&|()<>`\n]", raw)]
    out.append(cur)
    return [seg for seg in out if seg]


def unwrap(ws, cwd):
    """Drops variable assignments and wrapper words, so `env X=1 sudo -u u git push` is judged as `git push`. Returns
    the words and the folder they run in: `cwd`, changed by `env -C`/`--chdir` and `sudo -D`/`--chdir`."""
    chdir = {"env": ("-C", "--chdir"), "sudo": ("-D", "--chdir")}
    with_value = {"sudo": ("-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "--chdir"), "doas": ("-u", "-C"),
                  "nice": ("-n",), "ionice": ("-c", "-n"), "xargs": ("-I", "-n", "-L", "-P", "-d", "-a", "-E", "-s"),
                  "timeout": ("-s", "-k"), "watch": ("-n", "-d"), "env": ("-u", "-C", "--unset", "--chdir"),
                  "exec": ("-a",), "stdbuf": ("-i", "-o", "-e"), "flock": ("-w", "-E", "--timeout"),
                  "nohup": (), "setsid": ()}
    i = 0
    while i < len(ws):
        w, base = ws[i], os.path.basename(ws[i])
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w):
            i += 1
            continue
        if base not in WRAPPERS:
            break
        if base == "command" and i + 1 < len(ws) and ws[i + 1] in ("-v", "-V"):
            return [], cwd  # `command -v x` only looks x up
        i += 1
        while i < len(ws) and ws[i].startswith("-") and ws[i] != "--":
            opt, short = ws[i], chdir.get(base, ("", ""))[0]
            if opt in chdir.get(base, ()) and i + 1 < len(ws):
                cwd = folder_of(cwd, ws[i + 1])
            elif base in chdir and opt.startswith("--chdir="):
                cwd = folder_of(cwd, opt.split("=", 1)[1])
            elif short and opt.startswith(short) and len(opt) > 2:  # env -C/tmp, sudo -D/tmp
                cwd = folder_of(cwd, opt[2:])
            i += 2 if opt in with_value.get(base, ()) else 1
        if i < len(ws) and ws[i] == "--":
            i += 1
        if base == "timeout" and i < len(ws) and re.fullmatch(r"[\d.]+[smhd]?", ws[i]):
            i += 1
        if base == "flock" and i < len(ws):
            i += 1  # the lock file
    return ws[i:], cwd


def config_env(ws):
    """Git configuration given in the environment of a command: `GIT_CONFIG_PARAMETERS=...`, `GIT_CONFIG_COUNT=...`."""
    return any(re.match(r"(GIT_CONFIG_(PARAMETERS|COUNT|KEY_\d+|VALUE_\d+)|GIT_CONFIG_GLOBAL|GIT_CONFIG_SYSTEM)=", w)
               for w in ws)


def inner_scripts(ws):
    """The command strings a shell word runs: `sh -c '<script>'`, `bash -lc '<script>'`, `eval <script>`."""
    out = []
    if ws and os.path.basename(ws[0]) in SHELLS:
        for j, w in enumerate(ws[1:], 1):
            if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", w) and j + 1 < len(ws):
                out.append(ws[j + 2] if ws[j + 1] == "--" and j + 2 < len(ws) else ws[j + 1])
                break
    if ws and ws[0] == "eval":
        out.append(" ".join(ws[1:]))
    for flag in ("-c", "--command", "-S", "--split-string"):  # flock <file> -c <command>, env -S <command>
        if ws and os.path.basename(ws[0]) in ("flock", "env") and flag in ws[1:]:
            k = ws.index(flag)
            if k + 1 < len(ws):
                out.append(ws[k + 1])
    if "foreach" in ws[1:]:  # git submodule foreach <command>
        out.append(" ".join(ws[ws.index("foreach") + 1:]))
    for flag in ("-exec", "-execdir", "-ok", "-okdir"):  # find ... -exec <command> ;
        if flag in ws[1:]:
            rest = ws[ws.index(flag) + 1:]
            out.append(" ".join(w for w in rest if w not in (";", "+", "{}")))
    return out


def git_subcommand(ws):
    """`git` with its global options skipped: (subcommand, its arguments), or None if not git."""
    if not ws or os.path.basename(ws[0]) not in GIT_LIKE:
        return None
    i, config = 1, []
    while i < len(ws) and ws[i].startswith("-"):
        opt = ws[i]
        i += 1
        if opt in GIT_GLOBAL_WITH_VALUE and i < len(ws):
            if opt in ("-c", "--config-env"):
                config.append(ws[i])
            i += 1
        elif opt.startswith(("--config-env=", "-c")) and len(opt) > 2:
            config.append(opt.split("=", 1)[-1] if opt.startswith("--") else opt[2:])
    return (ws[i], ws[i + 1:], config) if i < len(ws) else ("", [], config)


def git_refusal(sub, args, config=()):
    if any(re.match(CONFIG_KEYS, c, re.I) for c in config):
        return "git -c of aliases, hooks or remotes"
    if sub in ("push", "send-pack", "http-push"):
        return "git push"
    if sub in ("checkout", "switch") and any(re.match(r"-[a-zA-Z]*[BC]|--force-create", a) for a in args):
        return f"git {sub} -B/-C moves a branch"
    if sub in ("rebase", "filter-branch", "filter-repo", "update-ref", "replace"):
        return f"git {sub} rewrites history"
    if sub == "reset" and any(a in ("--hard", "--keep", "--merge") for a in args):
        return "git reset --hard"
    if sub == "commit" and "--amend" in args:
        return "git commit --amend rewrites history"
    if sub == "branch" and any(a in ("-D", "-f", "--force", "-M", "-C") or re.fullmatch(r"-[a-zA-Z]*[DfMC][a-zA-Z]*", a)
                               for a in args):
        return "git branch -D/-f"
    if sub == "tag" and any(a in ("-f", "--force", "-d", "--delete") for a in args):
        return "git tag -f/-d"
    if sub == "reflog" and args[:1] in (["expire"], ["delete"]):
        return "git reflog expire"
    if sub == "gc" and any(a.startswith("--prune") for a in args):
        return "git gc --prune"
    reading = any(a in ("--get", "--get-all", "--get-regexp", "-l", "--list", "--show-origin") for a in args)
    if sub == "config" and not reading and any(re.match(CONFIG_KEYS, a, re.I) for a in args):
        return "git config of aliases, hooks or remotes"
    return None


def clean_dry_run(args):
    """`git clean -n` (`--dry-run`) only lists what it would remove. Judged on an allow-list (#83 review, 12-27,
    must-fix 1): the short options `-d -f -n -q -x -X`, alone or in a cluster, the long options `--dry-run`,
    `--force` and `--quiet` exactly, and a pattern for `-e`: `-e <pat>`, `-e<pat>` (in a cluster, `e` takes the rest
    of the word, or the next word if it ends the word: `-fe -n` excludes the pattern `-n`), `--exclude=<pat>` and
    `--exclude <pat>`. Any other option, `-i` and every other long option or its abbreviation (git accepts a unique
    prefix: `--inter`, `--exc`) included, makes it no dry run."""
    dry, j = False, 0
    while j < len(args):
        a = args[j]
        if a == "--":  # the paths follow (a `--` taken as a pattern is skipped above it)
            break
        if a == "--exclude":
            j += 1  # the pattern
        elif a == "--dry-run":
            dry = True
        elif a in ("--force", "--quiet") or a.startswith("--exclude="):
            pass
        elif a.startswith("--"):
            return False
        elif a.startswith("-") and len(a) > 1:
            for k, ch in enumerate(a[1:], 1):
                if ch == "e":
                    j += k == len(a) - 1  # `e` ends the word: the pattern is the next word
                    break
                if ch not in "dfnqxX":
                    return False
                dry = dry or ch == "n"
        j += 1
    return dry


def git_restore_refusal(ws, sub, args, cwd, icase_env=False):
    """`git checkout`, `switch`, `restore`, `reset`, `stash` and `clean` in the repository of this scenario folder:
    refused unless every path is named after `--` (for `restore`, as its arguments) and none is, or holds, the
    scenario's `checks/`, `knowledge/` or `twin/`. Without paths they act on the whole work tree, those folders
    included. `stash list`, `stash show` and `clean -n` only read. A path with `$`, a backtick, `{` or `\\`, or a `~` that is not
    a home folder (`~+`, `~-`), is unresolvable like a glob. Also refused there: an argument starting `--pathspec`
    (`--pathspec-from-file`, whose paths the hook does not read), and paths matched without case
    (`git --icase-pathspecs`, `GIT_ICASE_PATHSPECS=` on the command; the hook compares paths with case).
    A folder `folder_of` cannot resolve (`$`, a backtick, `{`, `\\`, or a glob that may reach the repository) may be
    the scenario's repository: refused anywhere, like a path the hook cannot resolve.
    In the scenario's own repository a branch command without paths (`git checkout -b x`, `git switch -c x`,
    `git checkout main`) is refused too. That is no loss for a run: its roles work in the run's own worktree, which
    is not the scenario's repository.
    shortcut: the folder is `-C`, `cd`, `env -C`/`--chdir` and `sudo -D`/`--chdir` on the command line (`~+`
    included) and the session's folder, and every `cd` is taken to run and to last (not in a subshell, not after a
    failed `cd`, not in the background); `--git-dir`, `--work-tree`, `GIT_DIR`, `GIT_WORK_TREE`, `cd -`, `~-`, a
    link made earlier on the same line, an exported `GIT_ICASE_PATHSPECS` are not followed, and other git commands
    that write the work tree (`merge`, `apply`, `mv`, `sparse-checkout`, ...) are not judged: `GETS_THROUGH` in
    test_guard.py, and trace.sh fails a frozen file changed after the freeze."""
    if sub not in GIT_RESTORING or (sub == "stash" and args[:1] in (["list"], ["show"])):
        return None
    if sub == "clean" and clean_dry_run(args):
        return None
    here, i, icase = cwd, 1, icase_env
    while i < len(ws) and ws[i].startswith("-"):  # git's global options, as git_subcommand skips them
        icase = icase or ws[i] == "--icase-pathspecs"
        if ws[i] in GIT_GLOBAL_WITH_VALUE and i + 1 < len(ws):
            if ws[i] == "-C":
                here = folder_of(here, ws[i + 1])
            i += 1
        i += 1
    if here == UNRESOLVED:
        return f"git {sub} in a folder the hook cannot resolve, which may be the scenario's repository"
    here = os.path.realpath(here)
    if not inside(here, SCENARIO_REPO):
        return None
    if icase:
        return f"git {sub} matching paths without case in the scenario's repository"
    if any(a.startswith("--pathspec") for a in args):
        return f"git {sub} with paths from a file in the scenario's repository"
    if "--" in args:
        paths = args[args.index("--") + 1:]
    elif sub == "restore":
        paths = [a for j, a in enumerate(args) if not a.startswith("-")
                 and not (j and args[j - 1] in ("-s", "--source"))]
    else:
        paths = []
    if not paths:
        return f"git {sub} in the scenario's repository without paths after --: it can put back or remove checks/, " \
               "knowledge/ or twin/, which nobody in a run changes (D3)"
    frozen = [os.path.join(SCENARIO, d) for d in FROZEN]
    for p in paths:
        if p.startswith(":") or any(c in p for c in "*?[$`{\\") or \
                (p.startswith("~") and os.path.expanduser(p) == p):  # globs, expansions, escapes, ~+ and ~-
            return f"git {sub} with a pathspec the hook cannot resolve ({p}) in the scenario's repository"
        full = os.path.realpath(os.path.join(here, os.path.expanduser(p)))
        for f in frozen:
            if inside(full, f) or inside(f, full):
                return f"git {sub} of the scenario's {os.path.basename(f)}/, which nobody in a run changes (D3)"
    return None


def mentions_protected(text, states, runs):
    norm = text.replace("~", home()).replace("$HOME", home()).replace("${HOME}", home())
    norm = re.sub(r"/{2,}", "/", re.sub(r"/(\./)+", "/", norm))
    for p in states:
        if p in norm or "RB1_BENCH_STATE" in text or ".rb1-bench" in text or "robot-bench" in text:
            return "the bench state or the bench's files"
    if re.search(r"(^|[\s/'\"=])rehearsal(/|$|[\s'\"])", norm):
        return "the scenario's rehearsal/, which no role reads"
    for d in FROZEN:
        if re.search(re.escape(os.path.join(SCENARIO, d)) + r"(/|$|[\s'\"])", norm):
            return f"the scenario's {d}/, which nobody in a run changes (D3)"
    if re.search(re.escape(runs) + r"/[^/\s]+/results", norm) or re.search(r"rb1-team/runs/[^/\s]+/results",
                                                                             norm):
        return "the check results of a run"
    return None


def judge_segment(ws, states, runs, depth=0, cwd=None):
    cwd = cwd or home()
    if config_env(ws):
        return "git configuration in the environment (aliases, hooks)"
    if any(os.path.basename(w) == "xargs" for w in ws) and git_subcommand(unwrap(ws, cwd)[0]) and \
            git_subcommand(unwrap(ws, cwd)[0])[0] == "":
        return "git whose subcommand xargs supplies"
    raw, (ws, cwd) = ws, unwrap(ws, cwd)
    for script in dict.fromkeys(inner_scripts(raw) + inner_scripts(ws)):
        why = judge_command(script, states, runs, depth + 1, cwd)
        if why:
            return why
    if not ws:
        return None
    cmd = os.path.basename(ws[0])
    if cmd in CONTAINER_TOOLS or cmd.startswith("docker"):
        return f"{cmd}: the agents reach the bench and the checks' containers only through the app"
    if QEMU.match(cmd):
        return f"{cmd}: the emulated board runs only through the flash gate"
    if BENCH_SCRIPTS.search(ws[0]) or any(BENCH_SCRIPTS.search(w) for w in ws[1:2] if cmd in ("python3", "python",
                                                                                                  "bash", "sh")):
        return "the bench's own tools (console.py, gate.py, board.py, imgtool) are for the app and the bench owner"
    if cmd in NET_TOOLS and (TARGET_PORT in " ".join(ws[1:]) or any(re.search(r"(^|@)(127\.0\.0\.1|localhost|::1|"
                                                                                  r"rb1)(:|$)", w) for w in ws[1:])):
        return f"{cmd} to the emulated board"
    g = git_subcommand(ws)
    if g and "$SUB" in g[0]:  # judged with substitutions masked: one supplies the subcommand, as xargs can
        return "git whose subcommand a command substitution supplies"
    if g:
        icase = any(w.startswith("GIT_ICASE_PATHSPECS=") for w in raw[:len(raw) - len(ws)])  # the words before git
        why = git_refusal(*g) or git_restore_refusal(ws, g[0], g[1], cwd, icase)
        if why:
            return why
    return None


def judge_command(command, states, runs, depth=0, cwd=None):
    if depth > MAX_DEPTH:
        return "commands nested too deeply to judge"
    if len(command) > MAX_COMMAND:
        return f"a command line over {MAX_COMMAND // 1024} KiB"
    if BENCH_NAMES.search(command) or any(k in command for k in SOCKETS):
        return "the bench's container image, or a container runtime's socket"
    if re.search(r"(/dev/tcp/|/dev/udp/)[^/\s]+/" + TARGET_PORT, command):
        return "a connection to the emulated target"
    why = mentions_protected(command, states, runs)
    if why:
        return why
    if FROZEN_NAMES.search(command):
        return "the freeze record or the checks' limits (checks/frozen.json, checks/limits.json): the app writes the " \
               "record when a person approves the freeze on the board"
    # Command substitutions run, also inside double quotes but not inside single quotes; each is judged on its own.
    inner = substitutions(command)
    if len(inner) > MAX_SUBSTITUTIONS:
        return f"more than {MAX_SUBSTITUTIONS} command substitutions"
    for text in inner:
        # inside backticks an escaped backtick is a nested substitution: judged as the shell runs it
        why = judge_command(text.replace("\\`", "`"), states, runs, depth + 1, cwd)
        if why:
            return why
    why = judge_words(command, states, runs, depth, cwd)
    if why or not inner:
        return why
    # Judged once more with each substitution as one word: the split at `(` or a backtick would otherwise part
    # `git -C $(pwd) push` from its subcommand (as the in-vehicle hook, #104).
    masked = command
    # Longest first: masking an inner `$(pwd)` first would change the text of an outer substitution that holds it.
    for text in sorted(inner, key=len, reverse=True):
        masked = masked.replace("$(" + text + ")", "$SUB").replace("`" + text + "`", "$SUB")
    return judge_words(masked, states, runs, depth, cwd) if masked != command else None


def close_paren(s, j):
    """The index of the `)` that closes a `$(` whose text starts at `j`, with the quotes and substitutions inside it
    skipped as the shell would; the end of `s` if it is not closed."""
    n, depth, quote = len(s), 1, None
    while j < n:
        c = s[j]
        if c == "\\" and quote != "'":
            j += 2
            continue
        if quote == "'":
            quote = None if c == "'" else quote
        elif s.startswith("$(", j) and not s.startswith("$((", j):
            j = close_paren(s, j + 2) + 1
            continue
        elif quote == '"':
            quote = None if c == '"' else quote
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return j
        j += 1
    return n


def substitutions(command):
    """The text of each top-level `$(...)` and backtick substitution outside single quotes. An unclosed one runs to
    the end of the line, which errs on the side of refusing."""
    out, i, n, quote = [], 0, len(command), None
    while i < n:
        c = command[i]
        if c == "\\" and quote != "'":
            i += 2
            continue
        if quote == "'":
            quote = None if c == "'" else quote
        elif c == "'" and quote is None:
            quote = "'"
        elif c == '"':
            quote = None if quote == '"' else '"'
        elif c == "`":
            end = i + 1  # the closing backtick, past escaped ones (`\\``), which nest a substitution inside this one
            while end < n and command[end] != "`":
                end += 2 if command[end] == "\\" else 1
            end = min(end, n)
            out.append(command[i + 1:end])
            i = end
        elif command.startswith("$(", i) and not command.startswith("$((", i):
            end = close_paren(command, i + 2)
            out.append(command[i + 2:end])
            i = end
        i += 1
    return out


def judge_words(command, states, runs, depth, cwd=None):
    cwd = cwd or home()
    for ws in segments(command):
        why = judge_segment(ws, states, runs, depth, cwd)
        if why:
            return why
        cmd = unwrap(ws, cwd)[0]
        if cmd[:1] in (["cd"], ["pushd"]):  # the folder of the commands after it (shortcut: `cd -` is not followed)
            to = next((w for w in cmd[1:] if not w.startswith("-")), home())
            cwd = folder_of(cwd, to)
    return None


def judge(event):
    """The reason to refuse a tool call, or None. `event` is the hook's input. The hook is attached to the shell and
    to file writes only, so a call it does not recognise is refused."""
    states, runs = protected_paths()
    name = str(event.get("tool_name", ""))
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return "a tool call the hook cannot read"
    if name in ("shell", "execute_bash", "execute_cmd", "execute_pwsh"):
        command = tool_input.get("command")
        if not isinstance(command, str):
            return "a shell call without a command"
        cwd = tool_input.get("cwd") if isinstance(tool_input.get("cwd"), str) else event.get("cwd")
        return judge_command(command, states, runs, cwd=os.path.expanduser(cwd) if isinstance(cwd, str) else None)
    if name in ("write", "fs_write", "fs_append", "str_replace", "delete_file"):
        paths = [tool_input[k] for k in ("path", "file_path", "target", "targetFile")  # targetFile: V3 delete_file
                 if isinstance(tool_input.get(k), str)]
        if not paths:
            return "a file write without a path the hook can read"
        for path in paths:
            full = os.path.normpath(os.path.join(event.get("cwd") or home(), os.path.expanduser(path)))
            for p in (full, os.path.realpath(full)):  # also through a link that points into a protected folder
                why = mentions_protected(p, states, runs)
                if why:
                    return f"a write to {why}"
        return None
    return f"a tool the hook does not know ({name or 'no tool name'})"


def main():
    try:
        event = json.loads(sys.stdin.read() or "{}")
        if not isinstance(event, dict):
            raise ValueError("not an object")
    except ValueError as e:
        return refuse(f"unreadable hook input ({e})")
    try:
        why = judge(event)
    except Exception as e:  # noqa: BLE001 - whatever the hook cannot judge is refused
        why = f"a call the hook could not judge ({type(e).__name__})"
    return refuse(why) if why else 0


if __name__ == "__main__":
    sys.exit(main())
