"""ISLI AI v2.0 HTTP microservice for Freelancer.ma Manager."""

import os
import sys
from pathlib import Path
from typing import Any, Callable

SRC_DIR = Path(__file__).parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import jwt
import yaml
from fastapi import Depends, FastAPI, Header, HTTPException
from starlette.concurrency import run_in_threadpool

from freelancer_ma import (
    AccountManager,
    AuthenticationError,
    FreelancerError,
    FreelancerSession,
    LivewireClient,
    MissionsScraper,
    PlatformBlockedError,
)
from freelancer_ma.models import (
    FavoriteMissionRequest,
    LoginRequest,
    MissionDetailRequest,
    MissionSearchRequest,
    PublishMissionRequest,
    RevealBidPriceRequest,
    SubmitOfferRequest,
    SwitchCurrencyRequest,
)

MANIFEST_PATH = Path(__file__).parent / "isli-skill.yaml"
with MANIFEST_PATH.open("r", encoding="utf-8") as fh:
    MANIFEST = yaml.safe_load(fh)

app = FastAPI(
    title=MANIFEST.get("name", "Freelancer.ma Manager"),
    version=MANIFEST.get("version", "1.0.0"),
)

_session = FreelancerSession()
_livewire = LivewireClient(_session)
_scraper = MissionsScraper(_session, _livewire)
_account = AccountManager(_session, _livewire)


def verify_jwt(x_internal_auth: str = Header(...)) -> dict[str, Any]:
    """Verify ISLI Core internal HS256 JWT passed via X-Internal-Auth."""
    secret = os.environ.get("JWT_SECRET")
    if not secret:
        raise HTTPException(status_code=500, detail="JWT_SECRET environment variable not set")

    try:
        return jwt.decode(x_internal_auth, secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc


async def _run_tool(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Execute a synchronous tool function in a threadpool with uniform error mapping."""
    try:
        data = await run_in_threadpool(fn, *args, **kwargs)
        return {"status": "success", "data": data}
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except PlatformBlockedError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except FreelancerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/health")
def health_check() -> dict[str, str]:
    """ISLI USR health probe."""
    return {"status": "ok"}


@app.get("/.well-known/isli-manifest")
def get_manifest() -> dict[str, Any]:
    """Return the skill manifest as JSON."""
    return MANIFEST


@app.post("/login")
async def api_login(request: LoginRequest, _token: dict = Depends(verify_jwt)) -> dict[str, Any]:
    return await _run_tool(
        _account.login,
        email=request.email,
        password=request.password,
        cookies_json=request.cookies_json,
    )


@app.post("/session-status")
async def api_session_status(_token: dict = Depends(verify_jwt)) -> dict[str, Any]:
    return await _run_tool(_account.get_session_status)


@app.post("/search-missions")
async def api_search_missions(
    request: MissionSearchRequest,
    _token: dict = Depends(verify_jwt),
) -> dict[str, Any]:
    return await _run_tool(
        _scraper.search_missions,
        category=request.category,
        search=request.search,
        city=request.city,
        work_modes=request.work_modes,
        skill=request.skill,
        page=request.page,
        max_pages=request.max_pages,
    )


@app.post("/get-mission-detail")
async def api_get_mission_detail(
    request: MissionDetailRequest,
    _token: dict = Depends(verify_jwt),
) -> dict[str, Any]:
    return await _run_tool(_scraper.get_mission_detail, request.slug_or_url)


@app.post("/submit-offer")
async def api_submit_offer(
    request: SubmitOfferRequest,
    _token: dict = Depends(verify_jwt),
) -> dict[str, Any]:
    return await _run_tool(
        _account.submit_offer,
        slug_or_url=request.slug_or_url,
        message=request.message,
        price=request.price,
        edit_existing=request.edit_existing,
    )


@app.post("/toggle-favorite-mission")
async def api_toggle_favorite_mission(
    request: FavoriteMissionRequest,
    _token: dict = Depends(verify_jwt),
) -> dict[str, Any]:
    return await _run_tool(_account.toggle_favorite_mission, request.slug_or_url)


@app.post("/reveal-bid-price")
async def api_reveal_bid_price(
    request: RevealBidPriceRequest,
    _token: dict = Depends(verify_jwt),
) -> dict[str, Any]:
    return await _run_tool(
        _account.reveal_bid_price,
        slug_or_url=request.slug_or_url,
        bid_id=request.bid_id,
    )


@app.post("/get-account-dashboard")
async def api_get_account_dashboard(_token: dict = Depends(verify_jwt)) -> dict[str, Any]:
    return await _run_tool(_account.get_account_dashboard)


@app.post("/switch-currency")
async def api_switch_currency(
    request: SwitchCurrencyRequest,
    _token: dict = Depends(verify_jwt),
) -> dict[str, Any]:
    return await _run_tool(_account.switch_currency, request.currency)


@app.post("/publish-mission")
async def api_publish_mission(
    request: PublishMissionRequest,
    _token: dict = Depends(verify_jwt),
) -> dict[str, Any]:
    return await _run_tool(
        _account.publish_mission,
        title=request.title,
        description=request.description,
        category=request.category,
        budget=request.budget,
        work_mode=request.work_mode,
        city=request.city,
        skills=request.skills,
    )
