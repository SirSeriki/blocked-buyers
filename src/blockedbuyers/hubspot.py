"""HubSpot access. Reader and Writer are separate so finding people can never change data."""

from urllib.parse import urlencode

from .http import request
from .rules import CONTACT_PROPERTIES

BASE = "https://api.hubapi.com"
VERSION = "2026-09"
TASK_TO_CONTACT = 204


class Reader:
    def __init__(self, token: str, base: str = BASE):
        self.base = base
        self.headers = {"Authorization": f"Bearer {token}"}

    def _get(self, path, **params):
        return request("GET", f"{self.base}{path}?{urlencode(params)}", self.headers)

    def segment_member_ids(self, segment_id: str) -> list[str]:
        ids, after = [], None
        while True:
            params = {"limit": 250, **({"after": after} if after else {})}
            page = self._get(f"/crm/lists/{VERSION}/{segment_id}/memberships", **params)
            ids += [str(r["recordId"]) for r in page["results"]]
            after = page.get("paging", {}).get("next", {}).get("after")
            if not after:
                return ids

    def contacts(self, ids: list[str]) -> list[dict]:
        out = []
        for start in range(0, len(ids), 100):
            # A POST, but it only reads.
            page = request(
                "POST",
                f"{self.base}/crm/objects/{VERSION}/contacts/batch/read",
                self.headers,
                {
                    "properties": CONTACT_PROPERTIES,
                    "inputs": [{"id": i} for i in ids[start : start + 100]],
                },
            )
            out += page["results"]
        return out

    def suppressed_events(self, start_ms: int, end_ms: int) -> list[dict]:
        """Emails HubSpot refused to send. Uses the older v1 email events API."""
        events, offset = [], None
        while True:
            params = {
                "eventType": "SUPPRESSED",
                "startTimestamp": start_ms,
                "endTimestamp": end_ms,
                "limit": 1000,
                **({"offset": offset} if offset else {}),
            }
            page = self._get("/email/public/v1/events", **params)
            events += page.get("events", [])
            following = page.get("offset")
            if not page.get("hasMore"):
                return events
            if not following or following == offset:
                raise RuntimeError("HubSpot said there are more events but gave no new page.")
            offset = following


class Writer:
    def __init__(self, token: str, base: str = BASE):
        self.base = base
        self.headers = {"Authorization": f"Bearer {token}"}

    def create_task(self, buyer: dict, due_ms: int) -> str:
        """Ask the contact's owner to follow up personally."""
        who = buyer["name"] or buyer["email"]
        props = {
            "hs_timestamp": str(due_ms),
            "hs_task_subject": f"Reply to {who}: our follow-up was never sent",
            "hs_task_body": (
                f'{who} submitted "{buyer["asked_for"]}" on {buyer["asked_on"]}. '
                f"HubSpot blocked our email on {buyer['blocked_on']}. "
                f"Why: {buyer['reason']}. Please contact them directly."
            ),
            "hs_task_status": "NOT_STARTED",
            "hs_task_priority": "HIGH",
            "hs_task_type": "TODO",
        }
        if buyer["owner_id"]:
            props["hubspot_owner_id"] = buyer["owner_id"]
        link = {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": TASK_TO_CONTACT}
        body = {
            "properties": props,
            "associations": [{"to": {"id": buyer["contact_id"]}, "types": [link]}],
        }
        # Not repeatable: a retry after an unclear failure could create the task twice.
        path = f"/crm/objects/{VERSION}/tasks"
        return request("POST", f"{self.base}{path}", self.headers, body, repeatable=False)["id"]
