"""Build the Kiro agent templates of the rb1 team: the four AWS AI-DLC experts it uses, their definitions verbatim
as the prompt, plus how to work in Kiro Crew on the RB-1 firmware (adapted from the agent-team sample's make_templates.py).

    python3 make_templates.py <vendor/aidlc-workflows/agents> <out dir> <kirocrew binary>

Writes <out>/<name>.json, one per expert. Nothing else is touched; setup.sh copies them to ~/.kiro/agents/. The tools
are file reads and writes, shell commands, and one tool of Kiro Crew's own MCP server, ``local_knowledge_search``,
which answers from the knowledge source ``rb1``. The agent-team templates offer the whole server
(``@kirocrew-core``); its other tools (deploying an artifact to a public URL, running workflows and tasks, the browser,
messages to the user, writes to the knowledge library) are not offered to these roles. D2 in docs/kiro-crew-app.md says
what this allows.
"""
import json
import shlex
import sys
from pathlib import Path

KNOWLEDGE = "rb1"
CORE = "kirocrew-core"  # Kiro Crew's own MCP server (`kirocrew mcp-core`)
CORE_TOOLS = ("local_knowledge_search",)  # the only tools of it the roles get, and get without asking
# The bypass hook (item 6): refuses shell calls and writes that reach the bench, the run's check results, or push and
# rewrite history (../hooks/guard.py, defence in depth). `|| exit 2` keeps it closed when python3 or the file is
# missing, because Kiro lets a call run when a hook exits with any status other than 2.
GUARD = Path(__file__).resolve().parent.parent / "hooks" / "guard.py"

# member name → the AI-DLC expert it runs as, display name, one line in Chinese (what Kiro Crew's Teammates page
# shows). Names and display names are this team's own: Kiro Crew keeps both unique, and the agent-team sample's
# members carry the experts' names and the display names 开发, 架构, 质量 and 架构评审.
#
# A member's template has a name of its own, <member>-agent: Kiro Crew refuses a member named like any template in
# ~/.kiro/agents/ (code template_name_in_use), because it keeps the member's own copy of the template under the
# member's name.
TEAM = {
    "robot-developer": ("aidlc-developer-agent", "Robot 开发", "AI-DLC 开发专家：RB-1 固件的执行器保护改动"),
    "robot-architect": ("aidlc-architect-agent", "Robot 架构", "AI-DLC 架构专家：需求复核、设计和按源文件分工"),
    "robot-quality": ("aidlc-quality-agent", "Robot 质量", "AI-DLC 质量专家：测试先行，先失败的 Unity 单元测试"),
    "robot-architecture-reviewer": ("aidlc-architecture-reviewer-agent", "Robot 架构评审",
                                     "AI-DLC 架构评审：独立、只读，复核说明和保住的行为"),
}

CREW = f"""

---

## 在 Kiro Crew 里工作（RB-1 平衡机器人固件）

- 你是一支 agent 团队里的一员。编排器会把任务发给你：任务里写明了要做什么、你能改哪些文件、先读哪些上游产出、做完怎么提交。以任务为准，不做任务以外的事。
- **机器人说明、团队规则、变更请求、危害记录、推测试和事实条目都在 Kiro Crew 的知识库里**（来源「{KNOWLEDGE}」）。先用 `local_knowledge_search` 查知识库，再动手；产出里写引用，比如 `[RB1-NOTES p.7 §6.1]`、`[TR §4.2]`、`REQ-RB1-007 AC-3`、`HL-3`。知识库里没有的数据和规则不要编。
- 只改任务允许的文件。改完 `git add` 并 `git commit`，提交说明写成 `[角色] REQ-RB1-007 …`。
- 需求、推测试、事实条目和 `checks/frozen.json` 不归任何角色改：你可以提议冻结或改需求，批准由人在看板上做。
- 检查、孪生和台架上的动作由 app 跑，每次刷写和测试动作由人在操作台上批准：不要自己签名、连仿真板或跑 QEMU，不要动台架状态（`~/.rb1-bench`）、台架文件（`~/workplace/robot-bench`）和检查的结果目录，不要读 `rehearsal/`。
- 回复最后用三行总结：改了哪些文件、引用了哪些规范、还有没有没做完的。
"""


def official_prompt(official: Path, name: str) -> str:
    text = (official / f"{name}.md").read_text(encoding="utf-8")
    if text.startswith("---"):
        text = text.split("---", 2)[2]
    return text.replace("{{HARNESS_DIR}}", "aidlc/official").strip() + CREW


def template(name: str, display: str, desc: str, prompt: str, kirocrew: str) -> dict:
    return {
        "name": name,
        "description": f"{display} · {desc}",
        "prompt": prompt,
        "tools": tools(),
        "allowedTools": tools(),  # what the V2 engine approves
        "permissions": permissions(),  # what the V3 engine approves
        "includeMcpJson": False,
        "includeCrewContext": False,
        "mcpServers": {CORE: {"command": kirocrew, "args": ["mcp-core"]}},
        "hooks": guard_hooks(guard_command()),
    }


def tools() -> list:
    """The roles' tools, in V2's names: read, write, the shell, and CORE_TOOLS of Kiro Crew's server only."""
    return ["fs_read", "fs_write", "execute_bash", *(f"@{CORE}/{name}" for name in CORE_TOOLS)]


def permissions() -> dict:
    """The V3 engine's equivalent of allowedTools: read, write, the shell and skills without asking (V3 always offers
    its skill tools, as `kiro-cli agent upgrade` allows them), and CORE_TOOLS of Kiro Crew's server. Kiro's own fixed
    limits still apply: writes to .git/** and .kiro/agents ask, which a headless session treats as a deny."""
    rules = [{"capability": c, "effect": "allow"} for c in ("fs_read", "fs_write", "shell", "skill")]
    core = {"capability": "mcp", "match": [f"{CORE}/{name}" for name in CORE_TOOLS], "effect": "allow"}
    return {"rules": [*rules, core]}


def guard_hooks(command: str) -> list:
    """The bypass hook in the array form that both engines load (V2 and V3; measured with kiro-cli 2.34.0). The
    matchers are the tags `shell` and `write`: V2 does not evaluate regular expressions in a matcher, and V3 names
    the tools execute_bash and fs_write where V2 says shell and write."""
    return [{"name": f"rb1-guard-{tag}", "trigger": "PreToolUse", "matcher": tag,
             "action": {"type": "command", "command": command}} for tag in ("shell", "write")]


def guard_command() -> str:
    return f"python3 -I {shlex.quote(str(GUARD))} || exit 2"


def template_name(member: str) -> str:
    return f"{member}-agent"


def build(official: Path, out: Path, kirocrew: str) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for member, (expert, display, desc) in TEAM.items():
        name = template_name(member)
        path = out / f"{name}.json"
        t = template(name, display, desc, official_prompt(official, expert), kirocrew)
        path.write_text(json.dumps(t, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written


def main(argv: list) -> int:
    if len(argv) != 3:
        print("usage: python3 make_templates.py <vendor/aidlc-workflows/agents> <out dir> <kirocrew binary>", file=sys.stderr)
        return 2
    print(f"{len(build(Path(argv[0]), Path(argv[1]), argv[2]))} templates -> {argv[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
