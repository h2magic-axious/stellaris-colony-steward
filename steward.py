"""Local log observer. No desktop APIs, UI automation, or order dispatch."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from live import records


def watch(root, runtime):
    lock = runtime / "watch.pid"
    with lock.open("x") as f:
        f.write(str(os.getpid()))
    try:
        state = {}
        dirty = True
        tmp = runtime / "latest.tmp"
        for row in records(root / "logs/game.log", True, (runtime / "stop").exists, idle=True):
            if row is None:
                if dirty:
                    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf8")
                    tmp.replace(runtime / "latest.json")
                    dirty = False
                continue
            kind = row["kind"]
            if kind in ("RESET", "INVALID_FRAME"):
                state.clear()
            state[kind] = row
            dirty = True
    finally:
        lock.unlink()


def control(root, action):
    if not (root / "logs").is_dir():
        raise ValueError("找不到游戏日志目录")
    runtime = root / "cst_runtime"
    runtime.mkdir(exist_ok=True)
    lock, pause, stop = [runtime / name for name in ("watch.pid", "paused", "stop")]
    if action == "watch":
        return watch(root, runtime)
    if action == "start":
        if lock.exists():
            raise ValueError("监听锁已存在")
        stop.unlink(missing_ok=True)
        exe = Path(sys.executable)
        hidden = exe.with_name("pythonw.exe")
        proc = subprocess.Popen(
            [str(hidden if os.name == "nt" and hidden.exists() else exe),
             str(Path(__file__).resolve()), "watch", str(root.resolve())],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("监听启动失败")
            if lock.exists():
                break
            time.sleep(.03)
        else:
            raise TimeoutError("监听启动超时")
    elif action in ("pause", "stop"):
        pause.touch()
        if action == "stop":
            stop.touch()
            for _ in range(100):
                if not lock.exists():
                    break
                time.sleep(.03)
            else:
                raise TimeoutError("未确认监听退出，接单已关闭")
    elif action == "resume":
        if stop.exists():
            raise ValueError("请先 start")
        pause.unlink(missing_ok=True)
    cache = runtime / "latest.json"
    snapshot = json.loads(cache.read_text(encoding="utf8")).get("SNAPSHOT", {}) if cache.exists() else {}
    return dict(watch_lock=lock.exists(), orders_blocked=pause.exists() or stop.exists(),
                cached_date=snapshot.get("date"), colonies=snapshot.get("count"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "watch", "pause", "resume", "stop", "status"))
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    try:
        result = control(args.root, args.action)
        if result is not None:
            print(json.dumps(result))
    except (OSError, ValueError, RuntimeError) as exc:
        if sys.stderr is not None:
            parser.error(str(exc))
        sys.exit(1)
