"""Authenticated account actions for freelancer.ma."""

import os
import re
from typing import Any, Optional

from bs4 import BeautifulSoup

from .livewire import LivewireClient
from .scraper import normalize_mission_url
from .session import AuthenticationError, FreelancerError, FreelancerSession


class AccountManager:
    """Manage authentication, offers, favorites, dashboard, currency, and publishing."""

    def __init__(self, session: FreelancerSession, livewire: Optional[LivewireClient] = None) -> None:
        self.session = session
        self.livewire = livewire or LivewireClient(session)

    def login(
        self,
        *,
        email: Optional[str] = None,
        password: Optional[str] = None,
        cookies_json: Optional[str] = None,
    ) -> dict[str, Any]:
        """Authenticate using cookies JSON or email/password via POST /connexion."""
        if cookies_json:
            self.session.load_cookies_json(cookies_json)
            status = self.get_session_status()
            if not status["authenticated"]:
                raise AuthenticationError("Provided cookies did not yield an authenticated session.")
            return status

        resolved_email = email or os.environ.get("FREELANCER_MA_EMAIL")
        resolved_password = password or os.environ.get("FREELANCER_MA_PASSWORD")
        if not resolved_email or not resolved_password:
            raise AuthenticationError(
                "Missing credentials. Provide email/password or set FREELANCER_MA_EMAIL and FREELANCER_MA_PASSWORD."
            )

        login_page = self.session.get("/connexion")
        csrf_token = self.session.extract_csrf_token(login_page.text)
        if not csrf_token:
            raise AuthenticationError("Could not extract CSRF _token from /connexion.")

        resp = self.session.post(
            "/connexion",
            data={
                "_token": csrf_token,
                "email": resolved_email,
                "password": resolved_password,
            },
            headers={
                "Referer": self.session.resolve_url("/connexion"),
                "Origin": self.session.base_url,
            },
        )

        final_url = str(getattr(resp, "url", ""))
        if "/connexion" in final_url:
            soup = BeautifulSoup(resp.text, "html.parser")
            error_nodes = soup.select("[data-flux-error], .text-red-500, .text-red-600")
            err_msg = " ".join(n.get_text(" ", strip=True) for n in error_nodes if n.get_text(strip=True))
            raise AuthenticationError(err_msg or "Login failed: redirected back to /connexion.")

        status = self.get_session_status()
        if not status["authenticated"]:
            raise AuthenticationError("Login POST completed but /tableau-de-bord is still unauthenticated.")
        return status

    def ensure_authenticated(self) -> None:
        """Verify session is authenticated, attempting env-var login if needed."""
        status = self.get_session_status()
        if status["authenticated"]:
            return
        if os.environ.get("FREELANCER_MA_EMAIL") and os.environ.get("FREELANCER_MA_PASSWORD"):
            self.login()
            return
        raise AuthenticationError("Session is not authenticated. Call /login first or configure credentials.")

    def get_session_status(self) -> dict[str, Any]:
        """Check authentication status by probing /tableau-de-bord without following login redirect."""
        resp = self.session.get("/tableau-de-bord", allow_redirects=False)
        status_code = getattr(resp, "status_code", 200)
        location = str(resp.headers.get("location", "")) if hasattr(resp, "headers") else ""
        authenticated = status_code == 200 and "/connexion" not in location

        user_hint: Optional[str] = None
        currency: Optional[str] = None
        if authenticated:
            soup = BeautifulSoup(resp.text, "html.parser")
            title_tag = soup.find("title")
            h1 = soup.find("h1")
            user_hint = (
                " ".join(h1.get_text(" ", strip=True).split())
                if h1
                else (title_tag.get_text(" ", strip=True) if title_tag else None)
            )
            curr_match = re.search(r"\b(MAD|EUR|USD)\b", resp.text)
            currency = curr_match.group(1) if curr_match else None

        return {
            "authenticated": authenticated,
            "status_code": status_code,
            "user_hint": user_hint,
            "currency": currency,
            "cookies_count": len(self.session.export_cookies_dict()),
        }

    def submit_offer(
        self,
        *,
        slug_or_url: str,
        message: str,
        price: float,
        edit_existing: bool = False,
    ) -> dict[str, Any]:
        """Submit or edit an offer (devis) on a mission via Livewire missions.show."""
        self.ensure_authenticated()
        url = normalize_mission_url(slug_or_url)
        page = self.session.get(url)

        if edit_existing:
            updates = {"editMessage": message, "editPrice": price}
            method_name = "updateBid"
        else:
            updates = {"bidMessage": message, "bidPrice": price}
            method_name = "submitBid"

        result = self.livewire.call_component(
            page.text,
            "missions.show",
            updates=updates,
            calls=[{"path": "", "method": method_name, "params": []}],
            referer_url=url,
        )
        errors = (result.get("snapshot") or {}).get("memo", {}).get("errors", [])
        if errors:
            raise FreelancerError(f"Offer submission validation errors: {errors}")

        return {
            "mission_url": url,
            "action": method_name,
            "price": price,
            "effects": result.get("effects", {}),
        }

    def toggle_favorite_mission(self, slug_or_url: str) -> dict[str, Any]:
        """Toggle favorite status for a mission via Livewire missions.show."""
        self.ensure_authenticated()
        url = normalize_mission_url(slug_or_url)
        page = self.session.get(url)

        match = re.search(r"toggleFavoriteMission\((\d+)\)", page.text)
        if not match:
            raise FreelancerError("Could not find toggleFavoriteMission(<id>) on mission page.")
        mission_id = int(match.group(1))

        result = self.livewire.call_component(
            page.text,
            "missions.show",
            calls=[{"path": "", "method": "toggleFavoriteMission", "params": [mission_id]}],
            referer_url=url,
        )
        return {
            "mission_id": mission_id,
            "mission_url": url,
            "effects": result.get("effects", {}),
        }

    def reveal_bid_price(self, *, slug_or_url: str, bid_id: int) -> dict[str, Any]:
        """Reveal a bid price on a mission page via Livewire missions.show."""
        self.ensure_authenticated()
        url = normalize_mission_url(slug_or_url)
        page = self.session.get(url)

        result = self.livewire.call_component(
            page.text,
            "missions.show",
            calls=[{"path": "", "method": "viewBidPrice", "params": [bid_id]}],
            referer_url=url,
        )
        snap_data = (result.get("snapshot") or {}).get("data", {})
        return {
            "mission_url": url,
            "bid_id": bid_id,
            "revealed_bid_price_ids": snap_data.get("revealedBidPriceIds"),
            "effects": result.get("effects", {}),
        }

    def switch_currency(self, currency: str) -> dict[str, Any]:
        """Switch display currency on freelancer.ma (MAD, EUR, or USD)."""
        page = self.session.get("/missions")
        csrf_token = self.session.extract_csrf_token(page.text)
        if not csrf_token:
            raise FreelancerError("Could not extract CSRF token for currency switch.")

        resp = self.session.post(
            "/devise",
            data={"_token": csrf_token, "currency": currency},
            headers={"Referer": self.session.resolve_url("/missions")},
        )
        return {
            "currency": currency,
            "status_code": getattr(resp, "status_code", 200),
            "final_url": str(getattr(resp, "url", "")),
        }

    def get_account_dashboard(self) -> dict[str, Any]:
        """Fetch and summarize /tableau-de-bord, /mon-compte/missions, /mon-compte/messagerie, /mon-compte/favoris, and /parametres/profil."""
        self.ensure_authenticated()
        sections: dict[str, Any] = {}
        for key, path in (
            ("dashboard", "/tableau-de-bord"),
            ("missions", "/mon-compte/missions"),
            ("messages", "/mon-compte/messagerie"),
            ("favorites", "/mon-compte/favoris"),
            ("profile", "/parametres/profil"),
        ):
            resp = self.session.get(path)
            soup = BeautifulSoup(resp.text, "html.parser")
            headings = [" ".join(h.get_text(" ", strip=True).split()) for h in soup.find_all(["h1", "h2"])]
            links = [
                {"text": " ".join(a.get_text(" ", strip=True).split()), "href": a["href"]}
                for a in soup.find_all("a", href=True)
                if a.get_text(strip=True) and ("/mon-compte" in a["href"] or "/missions/" in a["href"] or "/suivi" in a["href"])
            ]
            snapshots = [
                s.get("memo", {}).get("name")
                for s in self.livewire.extract_snapshots(resp.text)
            ]
            sections[key] = {
                "url": str(getattr(resp, "url", self.session.resolve_url(path))),
                "headings": [h for h in headings if h][:10],
                "livewire_components": [name for name in snapshots if name],
                "links": links[:25],
                "text_excerpt": " ".join(soup.get_text(" ", strip=True).split())[:1000],
            }
        return sections

    def publish_mission(
        self,
        *,
        title: str,
        description: str,
        category: Optional[str] = None,
        budget: Optional[float] = None,
        work_mode: Optional[str] = None,
        city: Optional[str] = None,
        skills: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Publish a new mission via /missions/publier/."""
        self.ensure_authenticated()
        page = self.session.get("/missions/publier")
        snapshots = self.livewire.extract_snapshots(page.text)
        csrf_token = self.session.extract_csrf_token(page.text)

        if snapshots:
            comp_name = snapshots[0].get("memo", {}).get("name")
            if comp_name:
                updates: dict[str, Any] = {"title": title, "description": description}
                if category is not None:
                    updates["category"] = category
                if budget is not None:
                    updates["budget"] = budget
                if work_mode is not None:
                    updates["workMode"] = work_mode
                if city is not None:
                    updates["city"] = city
                if skills is not None:
                    updates["skills"] = skills

                result = self.livewire.call_component(
                    page.text,
                    comp_name,
                    updates=updates,
                    calls=[{"path": "", "method": "submit", "params": []}],
                    referer_url=self.session.resolve_url("/missions/publier"),
                )
                return {
                    "mode": "livewire",
                    "component": comp_name,
                    "effects": result.get("effects", {}),
                    "errors": (result.get("snapshot") or {}).get("memo", {}).get("errors", []),
                }

        if not csrf_token:
            raise FreelancerError("Missing CSRF token on /missions/publier.")

        form_data: dict[str, Any] = {
            "_token": csrf_token,
            "title": title,
            "description": description,
        }
        if category is not None:
            form_data["category"] = category
        if budget is not None:
            form_data["budget"] = budget
        if work_mode is not None:
            form_data["work_mode"] = work_mode
        if city is not None:
            form_data["city"] = city

        resp = self.session.post(
            "/missions/publier",
            data=form_data,
            headers={"Referer": self.session.resolve_url("/missions/publier")},
        )
        return {
            "mode": "form_post",
            "status_code": getattr(resp, "status_code", 200),
            "final_url": str(getattr(resp, "url", "")),
        }
