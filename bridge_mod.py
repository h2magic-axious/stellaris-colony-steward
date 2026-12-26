"""Generate the companion mod from a fixed set of Stellaris 4.6.2 hooks."""
from pathlib import Path

import argparse
import re
import tempfile
ACTIONS = ("building_queued", "building_unqueued", "building_complete",
           "building_upgraded", "building_replaced", "building_demolished",
           "district_queued", "district_unqueued", "district_complete",
           "district_demolished", "zone_complete")
TARGETS = ("district_city", "district_mining", "district_generator", "district_farming")
GUARD = "is_multiplayer = no is_ironman = no"
HUMAN = "exists = owner owner = { is_ai = no }"
DESC = 'name="Colony Steward Bridge"\nversion="0.2.0"\nsupported_version="4.6.*"\n'


def put(folder, name, text):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n", encoding="utf8")


def generate(folder):
    put(folder, "descriptor.mod", DESC)
    put(folder, "common/colony_automation_categories/csteward.txt",
        "planet_automation_cst = { available = { exists = owner owner = { is_ai = no } } }")
    for lang, label in [("english", "Colony Steward"), ("simp_chinese", "殖民地管家")]:
        loc = folder / f"localisation/{lang}/cst_l_{lang}.yml"
        loc.parent.mkdir(parents=True, exist_ok=True)
        loc.write_text(f'l_{lang}:\n planet_automation_cst:0 "{label}"\n planet_automation_cst_desc:0 "{label}"\n', encoding="utf-8-sig")
    rules = []
    for target in TARGETS:
        rules.append(f"""cst_request_{target} = {{
    available = {{
        {GUARD}
        {HUMAN}
        is_controlled_by = owner
        NOT = {{ has_planet_flag = cst_manual_hold }}
        has_planet_flag = cst_want_{target}
        free_district_slots > 0
        has_building_construction = no
        owner = {{ has_country_resource = {{ type = minerals amount >= 5500 }} }}
    }}
    category = "planet_automation_cst"
    emergency = yes
    prio_districts = {{ {target} }}
}}""")
    put(folder, "common/colony_automation_exceptions/csteward.txt", "\n".join(rules))
    hooks = ["on_single_player_save_game_load = { events = { csteward.1 } }",
             "on_monthly_pulse_country = { events = { csteward.2 } }"]
    events = [f"""namespace = csteward
event = {{
    id = csteward.1
    hide_window = yes
    is_triggered_only = yes
    trigger = {{ {GUARD} }}
    immediate = {{
        log = "CST1 RESET"
        every_playable_country = {{
            limit = {{ is_ai = no }}
            clear_variable = cst_ticket
            every_owned_colony = {{
                {" ".join("remove_planet_flag = cst_want_" + x for x in TARGETS)}
            }}
            country_event = {{ id = csteward.2 }}
        }}
    }}
}}
country_event = {{
    id = csteward.2
    hide_window = yes
    is_triggered_only = yes
    trigger = {{ {GUARD} is_ai = no }}
    immediate = {{
        export_resource_stockpile_to_variable = {{ resource = minerals variable = cst_min }}
        export_trigger_value_to_variable = {{ trigger = num_owned_colonies variable = cst_count }}
        log = "CST1 BEGIN [This.cst_count] [This.cst_min]"
        clear_variable = cst_count
        clear_variable = cst_min
        every_owned_colony = {{
            cst_identify = yes
            cst_observe = yes
        }}
        log = "CST1 END"
    }}
}}"""]
    for n, action in enumerate(ACTIONS, 10):
        extra = ""
        if action.startswith("district_"):
            for target in TARGETS:
                extra += f'\n        if = {{ limit = {{ last_district_changed = {target} }} carrier = {{ log = "CST1 DISTRICT [This.cst_key] {action} {target}" }} }}'
        if action.endswith(("_queued", "_unqueued", "_demolished", "_replaced")):
            extra += '\n        set_timed_planet_flag = { flag = cst_manual_hold days = 30 }'
            for target in TARGETS:
                extra += f'\n        remove_planet_flag = cst_want_{target}'
        hooks.append(f"on_{action} = {{ events = {{ csteward.{n} }} }}")
        scope = "planet" if action in ("district_complete", "building_complete", "building_upgraded") else "colony"
        events.append(f"""{scope}_event = {{
    id = csteward.{n}
    hide_window = yes
    is_triggered_only = yes
    trigger = {{ {GUARD} {HUMAN} }}
    immediate = {{
        cst_identify = yes
        carrier = {{ log = "CST1 EVENT [This.cst_key] {action}" }}{extra}
        cst_observe = yes
    }}
}}""")
    put(folder, "common/on_actions/csteward.txt", "\n".join(hooks))
    observe = """cst_observe = yes
    carrier = { log = "CST1 WORLD [This.cst_key] [This.cst_ctrl] [This.cst_busy] [This.cst_slots] [This.cst_h] [This.cst_a] [This.GetName]" }
    clear_variable = cst_h
    clear_variable = cst_a
    clear_variable = cst_slots
    clear_variable = cst_busy
    clear_variable = cst_ctrl"""
    # Planet callback scopes already refer to the carrier.
    for i, event in enumerate(events):
        event = event.replace("cst_observe = yes", observe)
        if event.startswith("planet_event"):
            event = re.sub(r'carrier = \{ (log = "[^"]+") \}', r'\1', event)
        events[i] = event
    put(folder, "events/csteward.txt", "\n".join(events))
    put(folder, "common/scripted_effects/csteward.txt", """
cst_identify = {
    if = {
        limit = { NOT = { is_variable_set = cst_key } }
        owner = {
            if = {
                limit = { NOT = { is_variable_set = cst_seq } }
                set_variable = { which = cst_seq value = 0 }
            }
            change_variable = { which = cst_seq value = 1 }
        }
        set_variable = { which = cst_key value = owner.cst_seq }
    }
}
cst_observe = {
    export_trigger_value_to_variable = { trigger = free_housing variable = cst_h }
    export_trigger_value_to_variable = { trigger = free_amenities variable = cst_a }
    export_trigger_value_to_variable = { trigger = free_district_slots variable = cst_slots }
    set_variable = { which = cst_busy value = 0 }
    if = {
        limit = { has_building_construction = yes }
        set_variable = { which = cst_busy value = 1 }
    }
    set_variable = { which = cst_ctrl value = 0 }
    if = {
        limit = { is_controlled_by = owner }
        set_variable = { which = cst_ctrl value = 1 }
    }

}
""")


def schedule(start, days):
    y, m, d = map(int, start.split("."))
    if not (1 <= y <= 9999 and 1 <= m <= 12 and 1 <= d <= 30 and 1 <= days <= 36000):
        raise ValueError("invalid start date or polling duration")
    base = y * 360 + (m-1) * 30 + d-1
    lines = []
    for n in range(base+1, base+days+1, 5):
        year, rem = divmod(n, 360)
        month, day = divmod(rem, 30)
        lines.append(f'{year}.{month+1:02d}.{day+1:02d} = "run cst_mail.txt"')
    return "\n".join(lines)


def install(root, start, days):
    """Install into an existing offline profile. Never overwrite user files."""
    timer = schedule(start, days)
    folder = root / "mod" / "colony_steward"
    desc = root / "mod" / "cst.mod"
    mail = root / "cst_mail.txt"
    commands = root / "commands_at_date.txt"
    if not (root / "mod").is_dir() or not (root / "logs").is_dir():
        raise ValueError("请指定包含 mod 和 logs 的群星用户目录")
    for path in (folder, desc, mail, commands, mail.with_suffix(".lock"), mail.with_suffix(".tmp")):
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)
    with tempfile.TemporaryDirectory(dir=root / "mod") as tmp:
        temp = Path(tmp) / "generated"
        generate(temp)
        temp.rename(folder)
    for path, body in [(desc, DESC + f'path="{folder.resolve().as_posix()}"'),
                       (mail, "event csteward.2"), (commands, timer)]:
        with path.open("x", encoding="utf8", newline="\n") as f:
            f.write(body + "\n")
    print("已安装到", folder)
    print("轮询范围", timer.splitlines()[0], "至", timer.splitlines()[-1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="为已退出游戏的单人测试配置安装通信组件")
    parser.add_argument("root", type=Path)
    parser.add_argument("--start", required=True, help="起始游戏日期，如 2255.05.30")
    parser.add_argument("--days", type=int, default=7200)
    args = parser.parse_args()
    install(args.root, args.start, args.days)
