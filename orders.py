from pathlib import Path
from bridge_mod import TARGETS, GUARD
import re


def request(key, target, nonce, ticket):
    if type(ticket) is not int or not 1 <= ticket <= 999999:
        raise ValueError('invalid ticket')
    if type(key) is not int or not 1 <= key <= 999999:
        raise ValueError("invalid colony key")
    if target not in TARGETS or not re.fullmatch("[a-f0-9]{16}", nonce):
        raise ValueError("invalid request")
    flags = " ".join("has_planet_flag = cst_want_" + x for x in TARGETS)
    return f"""every_playable_country = {{
    limit = {{ is_ai = no {GUARD} is_variable_set = cst_ticket check_variable = {{ which = cst_ticket value = {ticket} }} }}
    clear_variable = cst_ticket
    every_owned_colony = {{
        limit = {{ is_variable_set = cst_key check_variable = {{ which = cst_key value = {key} }} }}
        if = {{
            limit = {{
                is_controlled_by = owner
                free_district_slots > 0
                has_building_construction = no
                NOR = {{ has_planet_flag = cst_manual_hold {flags} }}
                owner = {{ has_country_resource = {{ type = minerals amount >= 5500 }} }}
            }}
            set_timed_planet_flag = {{ flag = cst_want_{target} days = 40 }}
            log = "CST1 ACK {nonce} {key} {target}"
        }}
        else = {{ log = "CST1 REJECT {nonce} {key} {target}" }}
    }}
}}
"""

import argparse
from contextlib import contextmanager
import json
import os
import secrets
import sys
import time
from live import Stream

IDLE = "event csteward.2\n"


def write_mail(path, text):
    tmp = path.with_suffix(".tmp")
    with tmp.open("x", encoding="ascii", newline="\n") as handle:
        handle.write(text)
    os.replace(tmp, path)


def effect(script):
    return "effect " + " ".join(script.split()) + "\n"


@contextmanager
def mailbox(root):
    path = root / "cst_mail.txt"
    lock = root / "cst_mail.lock"
    with lock.open("x") as f:
        f.write(str(os.getpid()))
    try:
        if path.is_symlink() or path.read_text(encoding="ascii") != IDLE:
            raise ValueError("信箱不是空闲状态，停止发送")
        try:
            current = IDLE

            def put(text):
                nonlocal current
                if path.is_symlink() or path.read_text(encoding="ascii") != current:
                    raise ValueError("信箱已被更改")
                write_mail(path, text)
                current = text

            yield put
        finally:
            if current != IDLE:
                put(IDLE)
    finally:
        lock.unlink()


def check_enabled(root):
    runtime = root / "cst_runtime"
    if any((runtime / x).exists() for x in ("paused", "stop")):
        raise ValueError("管家已停止接单。已发出的请求可能仍会执行，请核对队列")


def wait_for(log, offset, nonce, timeout, key, target=None):
    stream = Stream()
    frame = None
    end = time.monotonic() + timeout
    with log.open("rb") as f:
        f.seek(offset)
        while time.monotonic() < end:
            check_enabled(log.parent.parent)
            if log.stat().st_size < f.tell() or not os.path.samestat(log.stat(), os.fstat(f.fileno())):
                raise ValueError("日志已切换")
            start = f.tell()
            line = f.readline()
            if not line.endswith(b"\n"):
                f.seek(start)
                time.sleep(0.1)
                continue
            row = stream.feed(line.decode("utf8", errors="replace"))
            if row and row["kind"] == "RESET":
                raise ValueError("游戏已读档")
            if not row:
                continue
            kind = row["kind"]
            if kind == "SNAPSHOT":
                frame = row
            if kind == "INVALID_FRAME":
                raise ValueError("快照损坏")
            if target is None:
                if kind in ("EVENT", "DISTRICT") and row["key"] == key:
                    raise ValueError("玩家或游戏已变更队列")
                if kind == "PING" and row["detail"] == nonce:
                    if frame is None or frame["date"] != row["date"]:
                        raise ValueError("未取得当前完整快照")
                    return frame
            elif kind in ("ACK", "REJECT") and row["detail"].split() == [nonce, str(key), target]:
                return row
    raise TimeoutError("没有回执，结果未知。不要自动重发，请核对队列")


def send(root, key, name, target, timeout=30):
    log = root / "logs/game.log"
    nonce = secrets.token_hex(8)
    ticket = 1 + secrets.randbelow(999999)
    script = request(key, target, nonce, ticket)
    check_enabled(root)
    with mailbox(root) as put:
        # Require a fresh frame from the running game, never trust a cached log.
        offset = log.stat().st_size
        handshake = f"""every_playable_country = {{
            limit = {{ is_ai = no {GUARD} }}
            set_variable = {{ which = cst_ticket value = {ticket} }}
            country_event = {{ id = csteward.2 }}
            log = "CST1 PING {nonce}"
        }}"""
        put(effect(handshake))
        frame = wait_for(log, offset, nonce, timeout, key)
        world = frame["worlds"].get(str(key))
        if not world or world["name"] != name or not world["controlled"]:
            raise ValueError("殖民地名称、编号或控制权不匹配")
        if world["building_busy"] or world["slots"] <= 0:
            raise ValueError("已有施工或无区划空位")
        offset = log.stat().st_size
        check_enabled(root)
        put(effect(script))
        return wait_for(log, offset, nonce, timeout, key, target)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="单人非铁人测试档，发送一条运行时区划请求")
    cli.add_argument("root", type=Path)
    cli.add_argument("key", type=int)
    cli.add_argument("name")
    cli.add_argument("target", choices=TARGETS)
    cli.add_argument("--send", required=True, action="store_true")
    args = cli.parse_args()
    try:
        result = send(args.root, args.key, args.name, args.target)
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(0 if result["kind"] == "ACK" else 1)
