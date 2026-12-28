# Blocked buyers

Someone asks for a demo. The workflow fires. HubSpot decides not to send the email, and nobody is told. The person looks like a cold lead, but they never heard from you.

This finds those people, says why each one was blocked, and gives their owner a task to follow up personally.

## See it run

No account needed. It uses 1,000 made-up people whose real outcome is known, so the result can be checked.

    pip install -e ".[dev]"
    blocked-buyers demo

    Raised a hand:             1000
    Follow-up blocked:         210
      A rep reached them:      50
      Opted out, left alone:   22
      Never heard back:        138

    Check: 138 of 138 found, 0 wrongly flagged.

These numbers show the logic works. They are not a claim about how often this happens in real accounts.

## Why HubSpot holds the email back

| Reason code | What it means |
| --- | --- |
| `RECIPIENT_FATIGUE_SUPPRESSED` | They already had the maximum number of marketing emails for the period |
| `NON_MARKETABLE_CONTACT` | They aren't set as a marketing contact |
| `GRAYMAIL_SUPPRESSED` | They hadn't opened recent emails, so HubSpot skipped them |

## Who gets left out, and why

- People who unsubscribed. They made a choice, so they are never listed.
- People a rep has contacted since they asked.
- Blocks on campaign emails. Those limits are doing their job.
- Blocks from before the person asked.
- People with no request date. They are counted and reported, not guessed at.

## Use it on a HubSpot account

Build a segment in HubSpot of people who submitted a high-intent form, then:

    blocked-buyers find --segment 123 --days 30          # only reads
    blocked-buyers tasks out/blocked_buyers.csv          # dry run
    blocked-buyers tasks out/blocked_buyers.csv --commit # creates up to 10 tasks

Running `tasks` again skips people who already have one.

## Limits

- It filters on the event type `SUPPRESSED`. HubSpot's documentation spells it `SUPPRESSION`. If `find` returns nothing on an account you know has blocked emails, check this first.
- HubSpot doesn't publish a full list of reason codes. Codes other than the three above are ignored.
- It uses the most recent form a person submitted, so an older request can be missed.
- A task asks a person to decide. Check your own consent rules before contacting anyone.

Contains no employer or client code or data.
