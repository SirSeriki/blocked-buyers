import argparse
import csv
import os
import sys
import time
from dataclasses import fields
from pathlib import Path

from . import demo
from .http import ApiError
from .hubspot import Reader, Writer
from .rules import Buyer, find_blocked

DAY_MS = 86_400_000


def token() -> str:
    value = os.environ.get("HUBSPOT_TOKEN", "").strip()
    if not value:
        sys.exit("Set HUBSPOT_TOKEN first. See .env.example.")
    return value


def find(args):
    reader, now = Reader(token()), int(time.time() * 1000)
    contacts = reader.contacts(reader.segment_member_ids(args.segment))
    events = reader.suppressed_events(now - args.days * DAY_MS, now)
    report = find_blocked(contacts, events)
    demo.print_report(report)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, [x.name for x in fields(Buyer)])
        writer.writeheader()
        writer.writerows(b.as_row() for b in report.reachable)
    print(f"\nSaved {out}. It holds personal data, so keep it out of git.")


def tasks(args):
    """Create one task per row, remembering finished rows so a rerun can't duplicate them."""
    with open(args.csv_file, newline="", encoding="utf-8-sig") as f:
        buyers = list(csv.DictReader(f))
    log = Path(f"{args.csv_file}.done")
    done = set(log.read_text().split()) if log.exists() else set()
    todo = [b for b in buyers if b["contact_id"] not in done][: args.limit]
    if not args.commit:
        for b in todo:
            print(f"Would create a task for {b['name'] or b['email']} ({b['reason']})")
        print(f"Dry run: {len(todo)} tasks, {len(done)} already done. Add --commit to create them.")
        return
    writer = Writer(token())
    due = int(time.time() * 1000) + DAY_MS
    with log.open("a") as f:
        for b in todo:
            writer.create_task(b, due)
            f.write(b["contact_id"] + "\n")
            f.flush()
    print(f"Created {len(todo)} tasks.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="blocked-buyers", description="Find people HubSpot refused to email."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="run offline on 1,000 made-up people")
    f = sub.add_parser("find", help="read-only: list people whose follow-up was blocked")
    f.add_argument("--segment", required=True, help="ID of the segment of people who raised a hand")
    f.add_argument("--days", type=int, default=30)
    f.add_argument("--out", default="out/blocked_buyers.csv")
    t = sub.add_parser("tasks", help="create a HubSpot task for each person found")
    t.add_argument("csv_file")
    t.add_argument("--limit", type=int, default=10)
    t.add_argument("--commit", action="store_true", help="without this, nothing is written")
    args = parser.parse_args(argv)
    try:
        {"demo": lambda _: demo.run(), "find": find, "tasks": tasks}[args.command](args)
    except ApiError as err:
        sys.exit(f"Stopped: {err}")


if __name__ == "__main__":
    main()
