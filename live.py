"""Read complete monthly frames and individual queue events from Stellaris game.log."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import time

LINE = re.compile(r"\[(\d+\.\d+\.\d+)\] Log effect, .*?(?:\. |: )CST1 (.*)$")


def decode(line):
    match = LINE.search(line.strip())
    if not match:
        return None
    date, payload = match.groups()
    tag, _, data = payload.partition(" ")
    row = dict(date=date, kind=tag)
    try:
        if tag == "WORLD":
            key, controlled, busy, slots, housing, amenities, name = data.split(maxsplit=6)
            if controlled not in ("0", "1") or busy not in ("0", "1"):
                return None
            row.update(key=int(key), controlled=controlled == "1", building_busy=busy == "1",
                       slots=int(slots), housing=housing, amenities=amenities, name=name)
        elif tag == "BEGIN":
            count, minerals = data.split()
            row.update(count=int(count), minerals=minerals)
        elif tag in ("EVENT", "DISTRICT"):
            key, event, *target = data.split()
            row.update(key=int(key), event=event, target=target[0] if target else None)
        elif tag in ("ACK", "REJECT", "PING", "QUEUED"):
            row.update(detail=data)
        elif tag not in ("END", "RESET"):
            return None
    except (ValueError, IndexError):
        return None
    return row


class Stream:
    def __init__(self):
        self.frame = None

    def feed(self, line):
        row = decode(line)
        if row is None:
            return
        kind = row["kind"]
        if kind == "RESET":
            self.frame = None
        if kind == "BEGIN":
            self.frame = dict(row, kind="SNAPSHOT", worlds={})
            return
        if kind == "END":
            frame, self.frame = self.frame, None
            if frame and frame["date"] == row["date"] and len(frame["worlds"]) == frame["count"]:
                return frame
            return dict(kind="INVALID_FRAME", date=row["date"])
        if kind == "WORLD" and self.frame:
            key = str(row["key"])
            if key in self.frame["worlds"] or row["date"] != self.frame["date"]:
                self.frame = None
                return dict(kind="INVALID_FRAME", date=row["date"])
            self.frame["worlds"][key] = row
            return
        return row


def records(path, follow=False, stopped=lambda: False, idle=False):
    stream = Stream()
    pos, identity, pending, anchor = 0, None, b"", b""
    while not stopped():
        try:
            with path.open("rb") as f:
                stat = os.fstat(f.fileno())
                key = (stat.st_dev, stat.st_ino)
                f.seek(pos - len(anchor))
                if key != identity or stat.st_size < pos or f.read(len(anchor)) != anchor:
                    if identity is not None:
                        yield dict(kind="RESET", date=None)
                    stream, pos, identity, pending, anchor = Stream(), 0, key, b"", b""
                f.seek(pos)
                chunk = f.read(65536)
                pos = f.tell()
        except FileNotFoundError:
            if not follow:
                raise
            chunk = b""
        if chunk:
            anchor = (anchor + chunk)[-96:]
            lines = (pending + chunk).split(b"\n")
            pending = lines.pop()
            for line in lines:
                row = stream.feed(line.decode("utf8", errors="replace"))
                if row:
                    yield row
        elif follow:
            if idle:
                yield None
            time.sleep(0.25)
        else:
            return


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("log", type=Path)
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf8")
    for event in records(args.log, args.follow):
        print(json.dumps(event, ensure_ascii=False), flush=True)
