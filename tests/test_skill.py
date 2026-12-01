"""Unit and FastAPI contract tests for freelancer-ma-manager."""

import html
import json
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient

import main as app_main
from freelancer_ma.account import AccountManager
from freelancer_ma.livewire import LivewireClient
from freelancer_ma.scraper import MissionsScraper, normalize_mission_url
from freelancer_ma.session import AuthenticationError, FreelancerSession, PlatformBlockedError


class FakeCookies:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def set(self, name: str, value: str, **_kwargs) -> None:
        self._data[name] = value

    def items(self):
        return self._data.items()


class FakeHTTPClient:
    """Minimal fake HTTP client for offline unit tests."""

    def __init__(self, handler) -> None:
        self.cookies = FakeCookies()
        self._handler = handler
        self.calls: list[dict] = []

    def request(self, method: str, url: str, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self._handler(method, url, **kwargs)


def make_snapshot_attr(name: str, data: dict, errors: list | None = None) -> str:
    payload = {
        "memo": {"id": "abc123", "name": name, "errors": errors or []},
        "data": data,
    }
    return html.escape(json.dumps(payload), quote=True)


def test_health_and_manifest(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    client = TestClient(app_main.app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    manifest = client.get("/.well-known/isli-manifest")
    assert manifest.status_code == 200
    body = manifest.json()
    assert body["id"] == "freelancer-ma-manager"
    assert body["isli_version"] == "2.0"
    assert len(body["tools"]) == 10


def test_jwt_auth_enforcement(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    client = TestClient(app_main.app)

    no_header = client.post("/session-status", json={})
    assert no_header.status_code == 422

    bad_token = client.post(
        "/session-status",
        json={},
        headers={"X-Internal-Auth": "invalid.jwt.token"},
    )
    assert bad_token.status_code == 401

    good_token = jwt.encode({"sub": "isli-core"}, "test-secret", algorithm="HS256")
    monkeypatch.setattr(app_main._account, "get_session_status", lambda: {"authenticated": False})
    ok = client.post(
        "/session-status",
        json={},
        headers={"X-Internal-Auth": good_token},
    )
    assert ok.status_code == 200
    assert ok.json() == {"status": "success", "data": {"authenticated": False}}


def test_build_search_url_and_normalize():
    session = FreelancerSession(delay=0)
    scraper = MissionsScraper(session)

    url = scraper.build_search_url(
        category="developpement",
        search="python",
        city="casablanca",
        work_modes=["remote"],
        skill="django",
        page=2,
    )
    assert url.startswith("https://www.freelancer.ma/missions/developpement?")
    assert "search=python" in url
    assert "city=casablanca" in url
    assert "workModes%5B0%5D=remote" in url
    assert "skill=django" in url
    assert "page=2" in url

    assert normalize_mission_url("abc-123") == "https://www.freelancer.ma/missions/abc-123"
    assert normalize_mission_url("https://www.freelancer.ma/missions/abc-123") == "https://www.freelancer.ma/missions/abc-123"


def test_parse_missions_page_and_detail():
    snap = make_snapshot_attr(
        "missions",
        {"search": "python", "city": "", "workModes": [["remote"], {"s": "arr"}], "skill": None, "category": None},
    )
    listing_html = f"""
    <html><body>
      <div wire:snapshot="{snap}">
        <div class="card">
          <a href="https://www.freelancer.ma/missions/developpeur-python-senior-Abc123">Développeur Python Senior</a>
          <span>Sur invitation seulement</span>
        </div>
        <div class="card">
          <a href="https://www.freelancer.ma/missions/ia">IA</a>
        </div>
        <button wire:click="gotoPage(3, 'page')">3</button>
        <button wire:click="nextPage('page')">Next</button>
      </div>
    </body></html>
    """
    session = FreelancerSession(delay=0)
    scraper = MissionsScraper(session)
    parsed = scraper.parse_missions_page(listing_html, current_page=1)

    assert len(parsed["missions"]) == 1
    assert parsed["missions"][0]["slug"] == "developpeur-python-senior-Abc123"
    assert parsed["missions"][0]["invite_only"] is True
    assert parsed["filters"]["search"] == "python"
    assert parsed["filters"]["work_modes"] == ["remote"]
    assert parsed["pagination"]["has_next"] is True
    assert parsed["pagination"]["max_known_page"] == 3

    detail_snap = make_snapshot_attr(
        "missions.show",
        {"bidMessage": None, "bidPrice": None, "revealedBidPriceIds": [[], {"s": "arr"}]},
    )
    detail_html = f"""
    <html><head>
      <script type="application/ld+json">
        {{"@context":"https://schema.org","@graph":[{{"@type":"JobPosting","title":"Développeur Python Senior","description":"Mission FastAPI","datePosted":"2026-12-01"}}]}}
      </script>
    </head><body>
      <div wire:snapshot="{detail_snap}">
        <h1>Développeur Python Senior</h1>
        <h2>Devis envoyés (2)</h2>
        <button wire:click="toggleFavoriteMission(999)">Fav</button>
        <button wire:click="viewBidPrice(101)">View 101</button>
        <button wire:click="viewBidPrice(102)">View 102</button>
      </div>
    </body></html>
    """
    detail = scraper.parse_mission_detail(detail_html, url="https://www.freelancer.ma/missions/developpeur-python-senior-Abc123")
    assert detail["mission_id"] == 999
    assert detail["title"] == "Développeur Python Senior"
    assert detail["bids_count"] == 2
    assert detail["bid_ids"] == [101, 102]


def test_login_and_submit_offer_flow():
    mission_snap = make_snapshot_attr("missions.show", {"bidMessage": None, "bidPrice": None})
    updated_snap = json.dumps({"memo": {"id": "abc123", "name": "missions.show", "errors": []}, "data": {"bidMessage": "Bonjour", "bidPrice": 5000}})

    def handler(method: str, url: str, **kwargs):
        if method == "GET" and url.endswith("/connexion"):
            return SimpleNamespace(
                status_code=200,
                url=url,
                headers={},
                text='<form><input type="hidden" name="_token" value="csrf-123"></form>',
            )
        if method == "POST" and url.endswith("/connexion"):
            assert kwargs["data"]["_token"] == "csrf-123"
            return SimpleNamespace(status_code=200, url="https://www.freelancer.ma/tableau-de-bord", headers={}, text="<h1>Dashboard</h1>")
        if method == "GET" and url.endswith("/tableau-de-bord"):
            return SimpleNamespace(status_code=200, url=url, headers={}, text="<h1>Dashboard</h1><span>MAD</span>")
        if method == "GET" and url.endswith("/missions/test-slug"):
            return SimpleNamespace(
                status_code=200,
                url=url,
                headers={},
                text=f'<div data-csrf="csrf-123" data-update-uri="/livewire-88247ff2/update" wire:snapshot="{mission_snap}"></div>',
            )
        if method == "POST" and url.endswith("/livewire-88247ff2/update"):
            return SimpleNamespace(
                status_code=200,
                url=url,
                headers={},
                text="{}",
                json=lambda: {"components": [{"snapshot": updated_snap, "effects": {"dispatches": []}}]},
            )
        raise AssertionError(f"Unexpected call: {method} {url}")

    fake_http = FakeHTTPClient(handler)
    session = FreelancerSession(delay=0, http_client=fake_http)
    account = AccountManager(session, LivewireClient(session))

    status = account.login(email="user@example.com", password="secret")
    assert status["authenticated"] is True
    assert status["currency"] == "MAD"

    offer_res = account.submit_offer(slug_or_url="test-slug", message="Bonjour", price=5000)
    assert offer_res["action"] == "submitBid"
    assert offer_res["price"] == 5000


def test_phone_verification_raises_platform_blocked():
    def handler(_method: str, _url: str, **_kwargs):
        return SimpleNamespace(
            status_code=200,
            url="https://www.freelancer.ma/verifier-telephone",
            headers={},
            text="Verify phone",
        )

    session = FreelancerSession(delay=0, http_client=FakeHTTPClient(handler))
    with pytest.raises(PlatformBlockedError):
        session.get("/mon-compte/")


def test_bad_login_raises_auth_error():
    def handler(method: str, url: str, **_kwargs):
        if method == "GET":
            return SimpleNamespace(status_code=200, url=url, headers={}, text='<input name="_token" value="t1">')
        return SimpleNamespace(
            status_code=200,
            url="https://www.freelancer.ma/connexion",
            headers={},
            text='<div data-flux-error>Identifiants invalides</div>',
        )

    session = FreelancerSession(delay=0, http_client=FakeHTTPClient(handler))
    account = AccountManager(session)
    with pytest.raises(AuthenticationError, match="Identifiants invalides"):
        account.login(email="bad@example.com", password="wrong")
