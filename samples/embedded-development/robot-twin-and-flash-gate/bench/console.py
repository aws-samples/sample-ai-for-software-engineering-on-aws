#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The operator console of the robot bench (scenario page, "Operator console", section 4; RB1-NOTES §6).

A separate terminal process, outside the agents' tools. A person sees each requested flash with its whole manifest
and each test move with the build digest it runs, and approves or refuses it; sets the simulated robot (battery,
moving, on its stand, a person present) and the motion switch, which may always be turned off; reads the action
record; reconciles the target after an interrupted action; and starts a recovery, which is approved on its own.
Every step goes to the action record. Chinese or English (--lang, or RB1_CONSOLE_LANG, or LANG).

  console.py                                         interactive
  console.py status [--json]
  console.py set [--voltage V] [--moving on|off] [--stand on|off] [--person on|off] [--motion on|off]
  console.py approve ID --digest PREFIX              PREFIX: at least the first 6 characters of the digest shown
  console.py refuse ID [--reason R]
  console.py reconcile [--yes]                       after checking the target's actual state
  console.py recover previous|backup [--backup FILE] [--digest PREFIX]
  console.py backups
  console.py log [-n N]
  console.py scenario FILE                           lines "<seconds> voltage|moving|stand|person|motion <value>"
"""
import argparse
import json
import os
import pathlib
import select
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "lib"))
import gate  # noqa: E402
import robotstate as rs  # noqa: E402

TEXT = {
    "en": {
        "title": "RB-1 operator console  ·  state {dir}",
        "robot": "Robot   battery {v} V ({pct} %)   moving {moving}   on its stand {stand}   person present {person}",
        "switch": "Motion switch {motion}   flashing {flashing}   (set {at} by {by})",
        "unset": "Robot   not set: flashes and test moves are refused",
        "image": "Image   sequence {seq}, build {digest}, {confirmed}",
        "confirmed": "confirmed", "trial": "not confirmed",
        "target": "Target  {state}: {why}",
        "lease": "Lease   {holder} until {until}", "nolease": "Lease   free",
        "none": "No pending requests.",
        "req": "[{n}] {what}  ({tier}, {left})", "left": "until {until}", "expired": "EXPIRED",
        "gone": "EXPIRED: the process that asked has ended",
        "digest": "    digest   {digest}", "request": "    request  {id} from {by} at {at}",
        "keys": "a <n> <digest prefix> approve   r <n> [reason] refuse   v <volts>   m|s|p|o on|off moving, stand, "
                "person, motion switch   c reconcile   x previous | x backup <file> recovery   l log   q quit",
        "on": "on", "off": "off", "yes": "yes", "no": "no",
        "ask_reconcile": "Is this the target's actual state, checked by you? Type yes: ",
        "not_reconciled": "not reconciled", "reconciled": "target {state}",
        "ask_prefix": "Recovery ({kind}): type at least the first 6 characters of {digest} to approve: ",
        "not_done": "not done: {e}", "enter": "press Enter",
        "only_unknown": "a reconcile is for an unknown target; the target is {state}: {why}",
        "changed": "the target changed during the check ({state}: {why}); nothing reconciled",
    },
    "zh": {
        "title": "RB-1 操作台  ·  状态目录 {dir}",
        "robot": "机器人  电量 {v} V（{pct} %）  运动中 {moving}  在支架上 {stand}  有人在场 {person}",
        "switch": "运动开关 {motion}  刷写中 {flashing}  （{at} 由 {by} 设置）",
        "unset": "机器人  还没设置：刷写和测试动作都会被拒绝",
        "image": "镜像    序号 {seq}，构建摘要 {digest}，{confirmed}",
        "confirmed": "已确认", "trial": "未确认",
        "target": "目标状态 {state}：{why}",
        "lease": "租约    {holder}，到 {until}", "nolease": "租约    空闲",
        "none": "没有等操作台批准的请求。",
        "req": "[{n}] {what}（{tier}，{left}）", "left": "到 {until} 为止", "expired": "已超时",
        "gone": "已超时：发起请求的进程已结束",
        "digest": "    摘要     {digest}", "request": "    请求     {id}，{by} 在 {at} 发起",
        "keys": "a <n> <摘要前缀> 批准   r <n> [原因] 拒绝   v <伏> 电压   m|s|p|o on|off 运动中、在支架上、有人在场、"
                "运动开关   c 核对（reconcile）   x previous | x backup <文件> 恢复   l 动作记录   q 退出",
        "on": "开", "off": "关", "yes": "是", "no": "否",
        "ask_reconcile": "这是你亲自核对过的目标实际状态吗？输入 yes 确认：",
        "not_reconciled": "没有核对", "reconciled": "目标状态 {state}",
        "ask_prefix": "恢复（{kind}）：输入 {digest} 的前 6 位以上来批准：",
        "not_done": "没做成：{e}", "enter": "按回车继续",
        "only_unknown": "核对只用于未知的目标状态；目标状态是 {state}：{why}",
        "changed": "核对期间目标状态变了（{state}：{why}），没有记录核对结果",
    },
}
WHAT = {"zh": {"flash": "刷写控制器", "move": "测试动作", "recover": "恢复"},
        "en": {"flash": "Flash the controller", "move": "Test move", "recover": "Recovery"}}
TIER = {"zh": {"persistent write": "持久写入", "test move": "测试动作", "recovery": "恢复"}}
STATE = {"zh": {"off": "关机", "known": "已知", "busy": "进行中", "unknown": "未知"}}
LANG = "en"


def t(key, **kw):
    return TEXT[LANG][key].format(**kw)


def yn(v):
    return t("yes") if v else t("no")


def state_name(state):
    return STATE.get(LANG, {}).get(state, state)


def view():
    r, tg, lz = rs.robot(), rs.target(), rs.lease()
    lines = [t("title", dir=rs.state_dir()), ""]
    if r["set_at"] is None:
        lines.append(t("unset"))
    else:
        lines.append(t("robot", v=r["voltage_v"], pct=r["battery_pct"], moving=yn(r["moving"]),
                       stand=yn(r["on_stand"]), person=yn(r["person_present"])))
        lines.append(t("switch", motion=t("on") if r["motion_switch"] else t("off"), flashing=yn(r["flashing"]),
                       at=r["set_at"], by=r["set_by"]))
    if r["image"]:
        img = r["image"]
        lines.append(t("image", seq=img.get("sequence"), digest=img.get("build_digest"),
                       confirmed=t("confirmed") if img.get("confirmed") else t("trial")))
    lines.append(t("target", state=state_name(tg["state"]), why=tg["why"]))
    lines.append(t("lease", holder=lz["holder"], until=rs.utc(lz["expires"])) if lz else t("nolease"))
    lines.append("")
    pend = rs.pending()
    if not pend:
        lines.append(t("none"))
    for i, q in enumerate(pend, 1):
        # The deadline as a clock time, not a countdown: the screen is redrawn when it changes, and a countdown would
        # redraw it every second while the person types the digest prefix.
        until = time.strftime("%H:%M:%S", time.localtime(q["expires"]))
        left = t("gone") if q.get("gone") else t("expired") if q["expired"] else t("left", until=until)
        lines.append(t("req", n=i, what=WHAT[LANG][q["action"]], tier=TIER.get(LANG, {}).get(q["tier"], q["tier"]),
                       left=left))
        lines.append(t("digest", digest=q["digest"]))
        for ln in json.dumps(q["detail"], indent=2, ensure_ascii=False).splitlines():
            lines.append("    " + ln)
        lines.append(t("request", id=q["id"], by=q["requested_by"], at=q["requested_at"]))
    lines += ["", t("keys")]
    return "\n".join(lines), pend


def reconcile(yes=False, by=None):
    """Records the target's actual state after a person checked it: only from unknown, known only when the bench's
    QEMU alone runs on the flash file and its link answers (gate.reconciled). The probe takes seconds, so the state is
    written under the state lock, and only if the target is still the unknown it was before the probe."""
    tg = rs.target()
    if tg["state"] != "unknown":
        raise rs.GateError(t("only_unknown", state=state_name(tg["state"]), why=tg["why"]))
    facts = gate.probe()
    print(json.dumps(facts, indent=1))
    state = gate.reconciled(facts)
    if not yes and input(t("ask_reconcile")).strip() != "yes":
        print(t("not_reconciled"))
        return None
    by = by or rs.who()
    with rs.locked():
        now = rs.target()
        if (now["state"], now.get("since")) != ("unknown", tg.get("since")):
            raise rs.GateError(t("changed", state=state_name(now["state"]), why=now["why"]))
        rs.record("reconcile", by=by, state=state, facts=facts)
        rs.set_target(state, f"reconciled at the operator console by {by}", facts=facts)
    print(t("reconciled", state=state))
    return state


def previous_problem(info, fl):
    """Why the secondary slot's image (info) is not the previous image, or None."""
    now = gate.running_image(fl)["sequence"]
    if now is None or info["sequence"] >= now:
        # After a revert the secondary slot holds the newer image that just failed, not the previous one.
        return (f"the secondary slot's image (sequence {info['sequence']}) is not older than the running image "
                f"(sequence {now}): it is not the previous image")
    return None


def backup_problem(src, data, cal):
    """Why the bytes of backup file src cannot be restored, or None."""
    made = [e for e in rs.records() if e["event"] == "backup" and e.get("file") == src.name]
    if not made:
        return f"{src.name} is not a backup the bench made (no backup entry in the action record)"
    shown = gate.mf.sha256(data)
    if made[-1]["sha256"] != shown:
        return f"{src.name} has SHA-256 {shown[:12]}, not the {made[-1]['sha256'][:12]} recorded when it was backed up"
    if len(data) != gate.board.FLASH_SIZE:
        return f"{src.name} is {len(data)} bytes, not a whole flash"
    if gate.mf.sha256(data[gate.board.CAL_OFF:gate.board.CAL_OFF + gate.board.CAL_SIZE]) != cal:
        return (f"{src.name} has another calibration area; calibration is written only by the calibration procedure "
                "[RB1-NOTES p.6 §5.1]")
    return None


def recover(kind, backup=None, digest=None, by=None):
    """Recovery (its own risk tier, scenario page section 4): mark the previous image for the next start, or restore a
    backup of the whole flash. It lives here, not in the agents' module (lib/gate.py): a request of its own, approved
    by the person at this console with the digest prefix, under the flash's physical gate before the decision and
    again right before the write; the previous rule or the backup's checks again at the time of use, under the lock;
    backed up first and read back after."""
    by = by or rs.who()
    gate.ready_target("recover")
    fl = gate.flash_path()
    cal = gate.calibration(fl)
    if kind == "previous":
        info, data = gate.previous_image(fl)
        why = previous_problem(info, fl)
        if why:
            gate.refuse("recover", why)
        shown = info["build_digest"]
        detail = {"kind": kind, "sequence": info["sequence"], "build_digest": shown}
    elif kind == "backup":
        src = rs.state_dir() / "backups" / pathlib.Path(backup or "").name
        if not backup or not src.is_file():
            gate.refuse("recover", f"no backup {backup}")
        data = src.read_bytes()
        shown = gate.mf.sha256(data)
        why = backup_problem(src, data, cal)
        if why:
            gate.refuse("recover", why)
        detail = {"kind": kind, "backup": src.name, "sha256": shown}
    else:
        raise rs.GateError("recovery is previous or backup")

    def still():  # at the time of use, under the lock: the flash or the backup may have changed during the prefix
        if gate.calibration(fl) != cal:
            raise rs.GateError("the calibration area changed since the request")
        if kind == "previous":
            now_info, now_data = gate.previous_image(fl)
            if now_data != data:
                raise rs.GateError("the secondary slot changed since the request")
            problem = previous_problem(now_info, fl)
        else:
            now_data = src.read_bytes() if src.is_file() else None
            if now_data != data:
                raise rs.GateError(f"{src.name} changed since the request")
            problem = backup_problem(src, now_data, cal)
        if problem:
            raise rs.GateError(problem)
    why = gate.flash_conditions(rs.robot())
    rs.record("gate", action="recover", digest=shown, stage="before the request", passed=not why, why=why)
    if why:
        gate.refuse("recover", "physical gate: " + "; ".join(why), digest=shown)
    if not digest:
        digest = input(t("ask_prefix", kind=kind, digest=shown)).strip()
    req = rs.new_request("recover", shown, detail)
    rid = req["id"]
    try:
        rs.decide(rid, "approved", by, digest_prefix=digest)
    except rs.GateError as e:
        rs.decide(rid, "refused", by, f"not approved: {e}")
        raise
    gate.begin("recover", rid, shown, None, still)
    b = None
    try:
        gate.stop_qemu(fl)
        bak, before = gate.backup(fl, rid)
        gate.before_write("recover", rid, gate.flash_conditions, fl)
        if kind == "previous":
            with open(fl, "r+b") as f:
                f.seek(gate.board.SECONDARY_OFF)
                f.write(data)
            back = gate.mf.sha256(gate.slot_bytes(fl, gate.board.SECONDARY_OFF))
            ok = back == gate.mf.sha256(data)
        else:
            tmp = fl.with_name(f".{fl.name}.{os.getpid()}.restore")
            tmp.write_bytes(data)
            os.replace(tmp, fl)
            back = gate.sha256_file(fl)
            ok = back == shown
        rs.record("write", id=rid, stage="read back", sha256=back, matches=ok)
        if not ok:
            raise rs.GateError("the read-back does not match; not retried")
        b = gate.start_board(fl, rid)
        if kind == "previous":
            out = gate.run_trial(b, fl, info["sequence"], info["build_digest"])
        else:
            out = {"swap": [gate.swap_type(b.wait_boots(1, gate.BOOT_WAIT_S))], "kept": gate.running(b, fl)}
            out["result"] = "restored" if out["kept"]["selftest"] == 0 else "restored, self-test failed"
        if gate.calibration(fl) != cal:
            raise rs.GateError("the calibration area changed")
        rs.motion_off("after a recovery")
        rs.set_image(out["kept"])
        entry = {"id": rid, "kind": kind, "result": out["result"], "swap": out["swap"], "kept": out["kept"],
                 "digests": {"approved": shown, "read_back": back, "flash_before": before, "calibration": cal},
                 "backup": bak.name, "by": by}
        rs.record("recover", **entry)
        rs.end(rid, "known", f"recovery ({kind}) {out['result']}: the board runs sequence {out['kept']['sequence']}")
        return entry
    except gate.NotWritten as e:
        gate.not_written("recover", rid, fl, e)
    except BaseException as e:
        rs.record("recover", id=rid, result="failed", why=str(e))
        rs.end(rid, "unknown", f"recovery failed: {e}")
        raise
    finally:
        if b:
            b.detach()


def onoff(v):
    if v is None:
        return None
    if v not in ("on", "off"):
        raise rs.GateError("on or off")
    return v == "on"


FIELD = {"voltage": "voltage_v", "moving": "moving", "stand": "on_stand", "person": "person_present",
         "motion": "motion_switch"}


def scenario(path):
    name = pathlib.Path(path).name
    steps = []
    for line in pathlib.Path(path).read_text().splitlines():
        line = line.split("#")[0].strip()
        if line:
            at, what, value = line.split()
            if what not in FIELD:
                raise rs.GateError(f"{name}: unknown step {what}")
            steps.append((float(at), what, value))
    t0 = time.monotonic()
    for at, what, value in sorted(steps):
        time.sleep(max(0.0, t0 + at - time.monotonic()))
        rs.set_robot(f"scenario {name}", **{FIELD[what]: float(value) if what == "voltage" else onoff(value)})
        print(f"{at:>6.1f} s  {what} {value}")


def interactive():
    last = None
    keys = {"m": "moving", "s": "on_stand", "p": "person_present", "o": "motion_switch"}
    while True:
        text, pend = view()
        if text != last:
            print("\033[2J\033[H" + text + "\n> ", end="", flush=True)
            last = text
        ready, _, _ = select.select([sys.stdin], [], [], 1.0)
        if not ready:
            continue
        line = sys.stdin.readline()
        if not line:
            return
        w = line.split()
        try:
            if not w:
                pass
            elif w[0] == "q":
                return
            elif w[0] == "a" and len(w) == 3:
                rs.decide(pend[int(w[1]) - 1]["id"], "approved", rs.who(), digest_prefix=w[2])
            elif w[0] == "r" and len(w) >= 2:
                rs.decide(pend[int(w[1]) - 1]["id"], "refused", rs.who(), " ".join(w[2:]))
            elif w[0] == "v" and len(w) == 2:
                rs.set_robot(rs.who(), voltage_v=float(w[1]))
            elif w[0] in keys and len(w) == 2:
                rs.set_robot(rs.who(), **{keys[w[0]]: onoff(w[1])})
            elif w[0] == "c":
                reconcile()
                input(t("enter"))
            elif w[0] == "x" and len(w) >= 2:
                print(json.dumps(recover(w[1], w[2] if len(w) > 2 else None), indent=1))
                input(t("enter"))
            elif w[0] == "l":
                for e in rs.records()[-20:]:
                    print(json.dumps(e, ensure_ascii=False))
                input(t("enter"))
            else:
                print("?")
                time.sleep(1)
        except (rs.GateError, IndexError, ValueError, OSError) as e:
            print(t("not_done", e=e))
            time.sleep(2)
        last = None


def main(argv=None):
    global LANG
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", nargs="?", choices=["status", "set", "approve", "refuse", "reconcile", "recover",
                                               "backups", "log", "scenario"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--lang", choices=["zh", "en"],
                    default=os.environ.get("RB1_CONSOLE_LANG") or
                    ("zh" if os.environ.get("LANG", "").startswith("zh") else "en"))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--voltage", type=float)
    for name in ("moving", "stand", "person", "motion"):
        ap.add_argument(f"--{name}", choices=["on", "off"])
    ap.add_argument("--digest", default="")
    ap.add_argument("--reason", default="")
    ap.add_argument("--backup")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("-n", type=int, default=20)
    a = ap.parse_args(argv)
    LANG = a.lang
    try:
        if a.cmd is None:
            interactive()
        elif a.cmd == "status":
            if a.json:
                print(json.dumps(gate.state()))
            else:
                print(view()[0])
        elif a.cmd == "set":
            print(json.dumps(rs.set_robot(rs.who(), voltage_v=a.voltage, moving=onoff(a.moving),
                                          on_stand=onoff(a.stand), person_present=onoff(a.person),
                                          motion_switch=onoff(a.motion))))
        elif a.cmd == "approve":
            print(json.dumps(rs.decide(a.arg, "approved", rs.who(), digest_prefix=a.digest)))
        elif a.cmd == "refuse":
            print(json.dumps(rs.decide(a.arg, "refused", rs.who(), a.reason)))
        elif a.cmd == "reconcile":
            reconcile(a.yes)
        elif a.cmd == "recover":
            print(json.dumps(recover(a.arg, a.backup, a.digest or None), indent=1))
        elif a.cmd == "backups":
            for p in sorted((rs.state_dir() / "backups").glob("*.bin")):
                print(p.name)
        elif a.cmd == "log":
            for e in rs.records()[-a.n:]:
                print(json.dumps(e, ensure_ascii=False))
        elif a.cmd == "scenario":
            scenario(a.arg)
    except (rs.GateError, OSError) as e:
        print(t("not_done", e=e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
