"""Mission search, filter, and detail scraper for freelancer.ma."""

import json
import re
from typing import Any, Optional
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .livewire import LivewireClient
from .session import BASE_URL, FreelancerSession

CATEGORY_SLUGS = {
    "ia",
    "redaction-traduction",
    "developpement",
    "graphisme",
    "marketing-vente",
    "bdd-reseau-cloud",
    "e-commerce-cms-erp",
    "autres-services",
}

NON_MISSION_PATHS = CATEGORY_SLUGS | {"publier", "saisie-manuelle"}


def normalize_mission_url(slug_or_url: str) -> str:
    """Convert a mission slug or URL into a canonical freelancer.ma mission URL."""
    cleaned = slug_or_url.strip()
    if cleaned.startswith("http://") or cleaned.startswith("https://"):
        return cleaned
    slug = cleaned.lstrip("/")
    if slug.startswith("missions/"):
        return f"{BASE_URL}/{slug}"
    return f"{BASE_URL}/missions/{slug}"


class MissionsScraper:
    """Scrape filtered mission listings and structured mission details."""

    def __init__(self, session: FreelancerSession, livewire: Optional[LivewireClient] = None) -> None:
        self.session = session
        self.livewire = livewire or LivewireClient(session)

    def build_search_url(
        self,
        *,
        category: Optional[str] = None,
        search: Optional[str] = None,
        city: Optional[str] = None,
        work_modes: Optional[list[str]] = None,
        skill: Optional[str] = None,
        page: int = 1,
    ) -> str:
        """Build a /missions URL with category path and filter query parameters."""
        base_path = f"{BASE_URL}/missions"
        if category:
            base_path = f"{base_path}/{category.strip('/')}"

        params: list[tuple[str, str]] = []
        if search:
            params.append(("search", search))
        if city:
            params.append(("city", city))
        if work_modes:
            for idx, mode in enumerate(work_modes):
                params.append((f"workModes[{idx}]", mode))
        if skill:
            params.append(("skill", skill))
        if page > 1:
            params.append(("page", str(page)))

        if not params:
            return base_path
        return f"{base_path}?{urlencode(params)}"

    def search_missions(
        self,
        *,
        category: Optional[str] = None,
        search: Optional[str] = None,
        city: Optional[str] = None,
        work_modes: Optional[list[str]] = None,
        skill: Optional[str] = None,
        page: int = 1,
        max_pages: int = 1,
    ) -> dict[str, Any]:
        """Scrape one or more pages of filtered missions."""
        all_missions: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        pages_fetched = 0
        last_pagination: dict[str, Any] = {}
        active_filters: dict[str, Any] = {}

        for current_page in range(page, page + max_pages):
            url = self.build_search_url(
                category=category,
                search=search,
                city=city,
                work_modes=work_modes,
                skill=skill,
                page=current_page,
            )
            resp = self.session.get(url)
            parsed = self.parse_missions_page(resp.text, current_page=current_page)
            pages_fetched += 1
            active_filters = parsed["filters"]
            last_pagination = parsed["pagination"]

            for item in parsed["missions"]:
                if item["url"] not in seen_urls:
                    seen_urls.add(item["url"])
                    all_missions.append(item)

            if not last_pagination.get("has_next"):
                break

        return {
            "count": len(all_missions),
            "pages_fetched": pages_fetched,
            "filters": active_filters,
            "pagination": last_pagination,
            "missions": all_missions,
        }

    def parse_missions_page(self, html_text: str, *, current_page: int = 1) -> dict[str, Any]:
        """Parse mission cards, filters, and pagination from /missions HTML."""
        soup = BeautifulSoup(html_text, "html.parser")
        missions: list[dict[str, Any]] = []
        seen_urls: set[str] = set()

        for anchor in soup.find_all("a", href=True):
            href = anchor["href"].split("?")[0].rstrip("/")
            if not href.startswith(f"{BASE_URL}/missions/"):
                continue
            slug = href[len(f"{BASE_URL}/missions/") :]
            if not slug or "/" in slug or slug in NON_MISSION_PATHS:
                continue
            if href in seen_urls:
                continue

            title = " ".join(anchor.get_text(" ", strip=True).split())
            if not title:
                continue

            seen_urls.add(href)
            card = anchor.find_parent(["article", "div", "li"])
            card_text = " ".join(card.get_text(" ", strip=True).split()) if card else ""
            invite_only = "sur invitation seulement" in card_text.lower()

            missions.append(
                {
                    "title": title,
                    "slug": slug,
                    "url": href,
                    "invite_only": invite_only,
                    "summary": card_text[:300] if card_text and card_text != title else None,
                }
            )

        filters: dict[str, Any] = {}
        try:
            snap, _raw = self.livewire.find_snapshot_by_name(html_text, "missions")
            snap_data = snap.get("data", {})
            filters = {
                "search": snap_data.get("search", ""),
                "city": snap_data.get("city", ""),
                "work_modes": snap_data.get("workModes", [[]])[0]
                if isinstance(snap_data.get("workModes"), list)
                else [],
                "skill": snap_data.get("skill"),
                "category": snap_data.get("category"),
            }
        except Exception:
            pass

        page_nums = [int(m) for m in re.findall(r"gotoPage\((\d+),\s*'page'\)", html_text)]
        max_known_page = max(page_nums) if page_nums else current_page
        has_next = "nextPage('page')" in html_text or max_known_page > current_page

        return {
            "missions": missions,
            "filters": filters,
            "pagination": {
                "current_page": current_page,
                "max_known_page": max_known_page,
                "has_next": has_next,
            },
        }

    def get_mission_detail(self, slug_or_url: str) -> dict[str, Any]:
        """Fetch and parse a single mission detail page."""
        url = normalize_mission_url(slug_or_url)
        resp = self.session.get(url)
        return self.parse_mission_detail(resp.text, url=url)

    def parse_mission_detail(self, html_text: str, *, url: str) -> dict[str, Any]:
        """Extract JSON-LD JobPosting, HTML metadata, and Livewire bids from a mission page."""
        soup = BeautifulSoup(html_text, "html.parser")

        job_posting: dict[str, Any] = {}
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            try:
                payload = json.loads(script.string or "{}")
            except json.JSONDecodeError:
                continue
            graph = payload.get("@graph", [payload]) if isinstance(payload, dict) else []
            for node in graph:
                if isinstance(node, dict) and node.get("@type") == "JobPosting":
                    job_posting = node
                    break

        h1 = soup.find("h1")
        title = job_posting.get("title") or (" ".join(h1.get_text(" ", strip=True).split()) if h1 else None)
        slug = url.rstrip("/").split("/")[-1]

        bid_ids = sorted({int(m) for m in re.findall(r"viewBidPrice\((\d+)\)", html_text)})
        fav_match = re.search(r"toggleFavoriteMission\((\d+)\)", html_text)
        mission_id = int(fav_match.group(1)) if fav_match else None

        devis_match = re.search(r"Devis envoyés\s*\((\d+)\)", html_text)
        bids_count = int(devis_match.group(1)) if devis_match else len(bid_ids)

        livewire_state: dict[str, Any] = {}
        try:
            snap, _raw = self.livewire.find_snapshot_by_name(html_text, "missions.show")
            snap_data = snap.get("data", {})
            livewire_state = {
                "bid_message": snap_data.get("bidMessage"),
                "bid_price": snap_data.get("bidPrice"),
                "revealed_bid_price_ids": snap_data.get("revealedBidPriceIds"),
            }
        except Exception:
            pass

        page_text = soup.get_text(" ", strip=True).lower()
        return {
            "mission_id": mission_id,
            "slug": slug,
            "url": url,
            "title": title,
            "description": job_posting.get("description"),
            "date_posted": job_posting.get("datePosted"),
            "valid_through": job_posting.get("validThrough"),
            "employment_type": job_posting.get("employmentType"),
            "job_location": job_posting.get("jobLocation"),
            "hiring_organization": job_posting.get("hiringOrganization"),
            "invite_only": "sur invitation seulement" in page_text,
            "bids_count": bids_count,
            "bid_ids": bid_ids,
            "livewire_state": livewire_state,
            "json_ld": job_posting,
        }
