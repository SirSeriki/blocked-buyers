import csv
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from blockedbuyers import cli, demo, hubspot
from blockedbuyers.http import ApiError
from blockedbuyers.rules import find_blocked

FATIGUE = "RECIPIENT_FATIGUE_SUPPRESSED"


def person(**props):
    base = {"email": "a@example.com", "recent_conversion_date": "2027-01-01T10:00:00Z"}
    return {"id": "1", "properties": {**base, **props}}


def event(at="2027-01-01T11:00:00+00:00", **kw):
    from datetime import datetime

    created = int(datetime.fromisoformat(at).timestamp() * 1000)
    base = {"recipient": "a@example.com", "created": created}
    return {**base, "appName": "Workflow", "suppressedReason": FATIGUE, **kw}


def test_finds_a_blocked_buyer_with_the_reason():
    buyer = find_blocked([person(firstname="Ada")], [event()]).reachable[0]
    assert (buyer.name, buyer.reason_code, buyer.blocked_on) == ("Ada", FATIGUE, "2027-01-01")


@pytest.mark.parametrize(
    "ignored",
    [
        event(at="2027-01-01T09:00:00+00:00"),  # blocked before they asked
        event(appName="Batch"),  # a campaign, not a follow-up
        event(suppressedReason="SOMETHING_ELSE"),
        event(recipient="b@example.com"),
    ],
)
def test_unrelated_events_do_not_count(ignored):
    assert find_blocked([person()], [ignored]).blocked == 0


def test_opted_out_people_are_never_listed():
    report = find_blocked([person(hs_email_optout="true")], [event()])
    assert report.opted_out == 1 and report.reachable == []


def test_people_a_rep_already_reached_are_not_listed():
    report = find_blocked([person(notes_last_contacted="2027-01-01T10:30:00Z")], [event()])
    assert report.already_contacted == 1 and report.reachable == []


def test_contact_before_the_request_does_not_count_as_a_reply():
    report = find_blocked([person(notes_last_contacted="2026-12-01T10:00:00Z")], [event()])
    assert len(report.reachable) == 1


def test_missing_request_date_is_reported_not_guessed():
    report = find_blocked([person(recent_conversion_date=None)], [event()])
    assert (report.no_date, report.blocked) == (1, 0)


def test_one_person_blocked_twice_is_one_row():
    report = find_blocked([person()], [event(), event(at="2027-01-02T11:00:00+00:00")])
    assert len(report.reachable) == 1 and report.reachable[0].times_blocked == 2


def test_demo_matches_the_known_answers():
    report, expected, found = demo.run()
    assert found == expected
    parts = len(report.reachable) + report.opted_out + report.already_contacted
    assert report.blocked == parts


@pytest.fixture
def server(monkeypatch):
    log, replies = [], []

    class Handler(BaseHTTPRequestHandler):
        def _go(self):
            size = int(self.headers.get("Content-Length") or 0)
            log.append((self.command, self.path, json.loads(self.rfile.read(size) or "null")))
            status, payload = replies.pop(0)
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        do_GET = do_POST = _go

        def log_message(self, *_):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", log, replies
    httpd.shutdown()
    httpd.server_close()


def test_reads_every_page_of_events(server):
    base, log, replies = server
    replies += [
        (200, {"events": [event()], "hasMore": True, "offset": "x"}),
        (200, {"events": [event()], "hasMore": False}),
    ]
    assert len(hubspot.Reader("t", base).suppressed_events(1, 2)) == 2
    query = parse_qs(urlparse(log[1][1]).query)
    assert query["offset"] == ["x"] and query["eventType"] == ["SUPPRESSED"]


def test_stuck_paging_stops_instead_of_looping(server):
    base, _, replies = server
    replies += [(200, {"events": [], "hasMore": True, "offset": "x"})] * 2
    with pytest.raises(RuntimeError):
        hubspot.Reader("t", base).suppressed_events(1, 2)


def test_segment_and_contacts_are_paged(server):
    base, log, replies = server
    replies += [
        (200, {"results": [{"recordId": "1"}], "paging": {"next": {"after": "n"}}}),
        (200, {"results": [{"recordId": "2"}]}),
        (200, {"results": []}),
        (200, {"results": []}),
    ]
    reader = hubspot.Reader("t", base)
    assert reader.segment_member_ids("9") == ["1", "2"]
    reader.contacts([str(i) for i in range(101)])
    assert [len(entry[2]["inputs"]) for entry in log[2:]] == [100, 1]


def write_csv(path):
    buyer = find_blocked([person(hubspot_owner_id="5")], [event()]).reachable[0].as_row()
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, buyer)
        writer.writeheader()
        writer.writerow(buyer)


def test_task_is_linked_and_never_created_twice(server, tmp_path, monkeypatch):
    base, log, replies = server
    replies += [(201, {"id": "77"})]
    monkeypatch.setenv("HUBSPOT_TOKEN", "t")
    monkeypatch.setattr(cli, "Writer", lambda t: hubspot.Writer(t, base))
    path = tmp_path / "b.csv"
    write_csv(path)
    cli.main(["tasks", str(path)])
    assert log == []  # dry run
    cli.main(["tasks", str(path), "--commit"])
    cli.main(["tasks", str(path), "--commit"])
    assert len(log) == 1
    body = log[0][2]
    assert body["properties"]["hubspot_owner_id"] == "5"
    assert body["associations"][0]["types"][0]["associationTypeId"] == 204


def test_unclear_task_failure_is_not_retried(server):
    base, log, replies = server
    replies += [(500, {})]
    row = find_blocked([person()], [event()]).reachable[0].as_row()
    with pytest.raises(ApiError):
        hubspot.Writer("t", base).create_task(row, 1)
    assert len(log) == 1
