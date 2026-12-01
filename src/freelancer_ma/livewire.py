"""Livewire 3 snapshot parser and /livewire-*/update client."""

import html
import json
import re
from typing import Any, Optional

from .session import FreelancerError, FreelancerSession


class LivewireClient:
    """Interact with Laravel Livewire 3 components on freelancer.ma."""

    DEFAULT_UPDATE_URI = "/livewire-88247ff2/update"

    def __init__(self, session: FreelancerSession) -> None:
        self.session = session

    def extract_update_uri(self, html_text: str) -> str:
        """Extract Livewire update URI from data-update-uri attribute."""
        match = re.search(r'data-update-uri="([^"]+)"', html_text)
        if match:
            return html.unescape(match.group(1))
        return self.DEFAULT_UPDATE_URI

    def extract_snapshots(self, html_text: str) -> list[dict[str, Any]]:
        """Parse all wire:snapshot JSON payloads from an HTML page."""
        raw_snaps = re.findall(r'wire:snapshot="([^"]+)"', html_text)
        snapshots: list[dict[str, Any]] = []
        for raw in raw_snaps:
            try:
                parsed = json.loads(html.unescape(raw))
                snapshots.append(parsed)
            except json.JSONDecodeError:
                continue
        return snapshots

    def find_snapshot_by_name(self, html_text: str, component_name: str) -> tuple[dict[str, Any], str]:
        """Find a specific Livewire component snapshot and its raw JSON string."""
        raw_snaps = re.findall(r'wire:snapshot="([^"]+)"', html_text)
        for raw in raw_snaps:
            decoded = html.unescape(raw)
            try:
                parsed = json.loads(decoded)
            except json.JSONDecodeError:
                continue
            if parsed.get("memo", {}).get("name") == component_name:
                return parsed, decoded
        raise FreelancerError(f"Livewire component '{component_name}' not found on page.")

    def call_component(
        self,
        html_text: str,
        component_name: str,
        *,
        updates: Optional[dict[str, Any]] = None,
        calls: Optional[list[dict[str, Any]]] = None,
        referer_url: Optional[str] = None,
    ) -> dict[str, Any]:
        """Send a Livewire 3 update request for a component found in html_text."""
        _parsed, raw_snapshot = self.find_snapshot_by_name(html_text, component_name)
        csrf_token = self.session.extract_csrf_token(html_text)
        if not csrf_token:
            raise FreelancerError("Missing CSRF token for Livewire update.")

        update_uri = self.extract_update_uri(html_text)
        payload = {
            "_token": csrf_token,
            "components": [
                {
                    "snapshot": raw_snapshot,
                    "updates": updates or {},
                    "calls": calls or [],
                }
            ],
        }
        headers = {
            "X-Livewire": "true",
            "X-CSRF-TOKEN": csrf_token,
            "Content-Type": "application/json",
            "Accept": "text/html, application/xhtml+xml, application/json",
        }
        if referer_url:
            headers["Referer"] = referer_url

        resp = self.session.post(update_uri, json_body=payload, headers=headers)
        if resp.status_code >= 400:
            raise FreelancerError(
                f"Livewire update failed (HTTP {resp.status_code}): {resp.text[:300]}"
            )

        try:
            body = resp.json()
        except Exception as exc:
            raise FreelancerError(f"Unexpected non-JSON Livewire response: {resp.text[:200]}") from exc

        components = body.get("components", [])
        if not components:
            return {"raw": body, "snapshot": None, "effects": {}}

        comp = components[0]
        snap_str = comp.get("snapshot")
        parsed_snap = json.loads(snap_str) if isinstance(snap_str, str) else snap_str
        return {
            "snapshot": parsed_snap,
            "effects": comp.get("effects", {}),
            "raw": body,
        }
