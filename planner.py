"""Offline Stellaris colony planning. No writes, network or game commands."""
import argparse
from collections import Counter
from decimal import Decimal, localcontext
import json
from pathlib import Path
import re
import sys
from zipfile import BadZipFile

from colonies import snapshot


# Conservative mapping for known vanilla districts. Legality still comes from offers.
GOALS = {
    "district_mining": "minerals",
    "district_generator": "energy",
    "district_farming": "food",
    "district_city": "housing",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"重复字段 {key}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      parse_float=Decimal, object_pairs_hook=unique_object,
                      parse_constant=lambda x: Decimal(x))


def amount(value):
    require(type(value) in (int, str, Decimal), "金额类型错误")
    if isinstance(value, Decimal):
        require(value.is_finite() and -12 <= value.as_tuple().exponent <= 17
                and value.adjusted() < 18, "金额越界或无效")
        value = format(value, "f")
    require(re.fullmatch(r"[0-9]{1,18}(\.[0-9]{1,12})?", str(value)), "金额越界或无效")
    return Decimal(value)


def amounts(data):
    require(isinstance(data, dict) and data, "缺少资源数据")
    return {key: amount(value) for key, value in data.items()}


def strings(data):
    return {key: format(value, "f") for key, value in data.items()}


def planet_id(value):
    require(isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,9}", value),
            "行星 ID 必须为十进制字符串")
    return value


def index_worlds(state):
    require(isinstance(state, dict) and isinstance(state.get("colonies"), list), "快照格式错误")
    require(isinstance(state.get("save_sha256"), str) and
            re.fullmatch("[a-f0-9]{64}", state["save_sha256"]), "快照摘要无效")
    worlds = {}
    for world in state["colonies"]:
        require(isinstance(world, dict), "殖民地格式错误")
        pid = planet_id(world.get("planet_id"))
        require(pid not in worlds, f"行星 ID 重复 {pid}")
        worlds[pid] = world
    return worlds


def template(state):
    index_worlds(state)
    return dict(mode="dry_run", save_sha256=state["save_sha256"],
                managed_planet_ids=[], goals={}, planet_goals={}, reserve_minerals=5000,
                max_per_planet=1, allow_demolition=False)


def validate_policy(state, policy, worlds):
    require(isinstance(policy, dict) and not policy.keys() - template(state).keys(),
            "策略格式错误或含未知字段")
    require(policy.get("mode") == "dry_run" and policy.get("allow_demolition") is False
            and type(policy.get("max_per_planet")) is int and policy["max_per_planet"] == 1,
            "仅支持 dry_run，禁止拆除，每星最多一项")
    require(policy.get("save_sha256") == state["save_sha256"], "存档已变化，请重新核对授权")
    ids = policy.get("managed_planet_ids")
    require(isinstance(ids, list), "缺少行星白名单")
    allowed = {planet_id(pid) for pid in ids}
    require(len(allowed) == len(ids) and allowed <= worlds.keys(), "授权行星重复或不存在")
    for key in ("goals", "planet_goals"):
        mapping = policy.get(key, {})
        require(isinstance(mapping, dict) and all(v in GOALS.values() for v in mapping.values()),
                "目标仅支持 minerals、energy、food、housing")
    require(policy.get("planet_goals", {}).keys() <= allowed, "单星目标超出授权范围")
    return allowed, amount(policy.get("reserve_minerals"))


def blocked(world, allowed):
    if world["planet_id"] not in allowed:
        return "未授权"
    if world.get("controlled") is not True:
        return "未确认玩家控制"
    if not isinstance(world.get("queue"), list):
        return "队列未知"
    if world["queue"]:
        return "已有订单"
    if world.get("automation") != "no":
        return "原版自动化已开启或状态未知"


def plan(state, policy, offers):
    worlds = index_worlds(state)
    allowed, reserve = validate_policy(state, policy, worlds)
    # Unknown stock is never available to spend.
    stock = state.get("stockpile")
    require(isinstance(stock, dict), "缺少库存")
    balance = amounts({k: v for k, v in stock.items() if v is not None})
    require("minerals" in balance, "矿物库存未知")
    require(isinstance(offers, list), "候选订单必须为数组")
    by_world = {pid: [] for pid in worlds}
    for offer in offers:
        require(isinstance(offer, dict), "订单格式错误")
        pid = planet_id(offer.get("planet_id"))
        require(pid in worlds, "候选订单引用未知行星")
        require(not offer.keys() - {"planet_id", "save_sha256", "cost", "action", "target", "legal"},
                "候选订单含未知字段")
        require(offer.get("save_sha256") == state["save_sha256"], "订单与快照不匹配")
        by_world[pid].append(offer)

    proposals, skipped = [], []
    for pid in sorted(worlds, key=int):
        world = worlds[pid]
        reason = blocked(world, allowed)
        if reason or not by_world[pid]:
            skipped.append(dict(planet_id=pid, reason=reason or "缺少候选订单"))
            continue
        goal = policy.get("planet_goals", {}).get(pid)
        designation = world.get("final_designation")
        if goal is None and isinstance(designation, str):
            goal = policy.get("goals", {}).get(designation)
        targets = Counter(o.get("target") for o in by_world[pid]
                          if isinstance(o.get("target"), str))
        selected = False
        for offer in by_world[pid]:
            target = offer.get("target")
            item = dict(planet_id=pid, target=target if isinstance(target, str) else None)
            if selected:
                reason = "已达到单星上限"
            elif offer.get("action") != "build_district" or not isinstance(target, str) or target not in GOALS:
                reason = "不支持的操作或区划"
            elif targets[target] > 1:
                reason = "重复候选，需核对价格与合法性"
            elif offer.get("legal") is not True:
                reason = "未确认可建"
            elif goal != GOALS[target]:
                reason = "未设置匹配目标"
            else:
                try:
                    cost = amounts(offer.get("cost"))
                except ValueError:
                    skipped.append(dict(**item, reason="价格缺失或无效"))
                    continue
                # Values have <=18 integral and <=12 fractional digits.
                with localcontext() as ctx:
                    ctx.prec = 40
                    after = balance.copy()
                    for resource, value in cost.items():
                        if resource not in balance or balance[resource] < value:
                            reason = f"{resource} 库存不足或未知"
                            break
                        after[resource] -= value
                    else:
                        if after["minerals"] < reserve:
                            reason = "低于矿物储备线"
                        else:
                            balance = after
                            selected = True
                            proposals.append(dict(**item, action="build_district", cost=strings(cost),
                                                  reason=f"符合 {goal} 目标且预算充足"))
                            continue
            skipped.append(dict(**item, reason=reason))
    return dict(mode="dry_run", save_sha256=state["save_sha256"], date=state.get("date"),
                proposals=proposals, skipped=skipped, remaining=strings(balance))


def main():
    parser = argparse.ArgumentParser(description="群星殖民地离线规划，仅输出建议")
    parser.add_argument("source", type=Path, help="存档 .sav 或 JSON 快照")
    parser.add_argument("policy", type=Path, nargs="?")
    parser.add_argument("offers", type=Path, nargs="?")
    parser.add_argument("--template", action="store_true", help="生成未授权任何行星的策略模板")
    args = parser.parse_args()
    if args.template and (args.policy or args.offers):
        parser.error("生成模板时只需提供存档或快照")
    if not args.template and not args.policy:
        parser.error("请提供策略文件或使用 --template")
    try:
        state = snapshot(args.source) if args.source.suffix.lower() == ".sav" else read_json(args.source)
        result = template(state) if args.template else plan(
            state, read_json(args.policy), read_json(args.offers) if args.offers else [])
    except (OSError, ValueError, BadZipFile, KeyError, IndexError, TypeError) as exc:
        parser.error(str(exc))
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
