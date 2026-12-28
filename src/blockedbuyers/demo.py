"""1,000 made-up people with known answers, to check the finder against."""

import random
from datetime import UTC, datetime, timedelta

from .rules import REASONS, find_blocked

NOW = datetime(2027, 1, 4, 9, tzinfo=UTC)
CASES = [  # (what really happened, share of people)
    ("got_email", 0.70),
    ("reachable", 0.14),
    ("rep_called", 0.05),
    ("opted_out", 0.03),
    ("blocked_before_asking", 0.05),
    ("campaign_blocked_only", 0.03),
]


def ms(moment):
    return int(moment.timestamp() * 1000)


def build(count=1000, seed=11):
    rng = random.Random(seed)
    contacts, events, truth = [], [], {}
    names, weights = zip(*CASES, strict=True)
    for i in range(1, count + 1):
        cid, case = str(i), rng.choices(names, weights)[0]
        asked = NOW - timedelta(hours=rng.randint(72, 700))
        truth[cid] = case
        contacts.append(
            {
                "id": cid,
                "properties": {
                    # Mixed case on purpose. HubSpot stores and logs addresses differently.
                    "email": f"Buyer{i}@example.com",
                    "firstname": "Buyer",
                    "lastname": cid,
                    "hubspot_owner_id": str(rng.randint(1, 4)),
                    "hs_email_optout": "true" if case == "opted_out" else None,
                    "notes_last_contacted": (
                        (asked + timedelta(hours=5)).isoformat() if case == "rep_called" else None
                    ),
                    "recent_conversion_event_name": rng.choice(["Book a demo", "Start a trial"]),
                    "recent_conversion_date": asked.isoformat(),
                },
            }
        )
        if case == "got_email":
            continue
        gap = timedelta(hours=-3 if case == "blocked_before_asking" else 1)
        events.append(
            {
                "recipient": f"buyer{i}@example.com",
                "created": ms(asked + gap),
                "appName": "Batch" if case == "campaign_blocked_only" else "Workflow",
                "suppressedReason": rng.choice(list(REASONS)),
            }
        )
    return contacts, events, truth


def run():
    contacts, events, truth = build()
    report = find_blocked(contacts, events)
    expected = {cid for cid, case in truth.items() if case == "reachable"}
    found = {b.contact_id for b in report.reachable}
    print("Made-up data with known answers.\n")
    print_report(report)
    print(f"\nCheck: {len(expected & found)} of {len(expected)} found, ", end="")
    print(f"{len(found - expected)} wrongly flagged.")
    return report, expected, found


def print_report(report):
    print(f"Raised a hand:             {report.raised}")
    print(f"Follow-up blocked:         {report.blocked}")
    print(f"  A rep reached them:      {report.already_contacted}")
    print(f"  Opted out, left alone:   {report.opted_out}")
    print(f"  Never heard back:        {len(report.reachable)}")
    for code, total in report.by_reason().most_common():
        print(f"    {total:>4}  {REASONS[code]}")
    if report.no_date:
        print(f"Skipped, no request date:  {report.no_date}")
