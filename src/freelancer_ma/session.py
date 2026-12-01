"""HTTP session, cookie, CSRF, and rate-limit management for freelancer.ma."""

import json
import os
import re
import threading
import time
from typing import Any, Optional
from urllib.parse import unquote, urljoin

from curl_cffi import requests as cf_requests

BASE_URL = "https://www.freelancer.ma"


class FreelancerError(Exception):
    """Base error for freelancer.ma client operations."""


class AuthenticationError(FreelancerError):
    """Raised when login fails or an authenticated session is required."""


class PlatformBlockedError(FreelancerError):
    """Raised when Cloudflare or phone/OTP verification blocks automated access."""


class FreelancerSession:
    """Thread-safe HTTP session wrapper for freelancer.ma with CSRF and throttling."""

    def __init__(
        self,
        timeout: Optional[float] = None,
        delay: Optional[float] = None,
        http_client: Optional[Any] = None,
    ) -> None:
        self.base_url = BASE_URL
        self.timeout = timeout if timeout is not None else float(os.environ.get("REQUEST_TIMEOUT", "20"))
        self.delay = delay if delay is not None else float(os.environ.get("REQUEST_DELAY", "1.5"))
        self._lock = threading.Lock()
        self._last_request_ts = 0.0
        self._client = http_client or cf_requests.Session(impersonate="chrome")
        self._load_env_cookies()

    def _load_env_cookies(self) -> None:
        raw = os.environ.get("FREELANCER_MA_COOKIES")
        if raw:
            self.load_cookies_json(raw)

    def load_cookies_json(self, cookies_json: str) -> None:
        """Load cookies from a JSON dict or list of cookie dicts."""
        data = json.loads(cookies_json)
        if isinstance(data, dict):
            for name, value in data.items():
                self._client.cookies.set(str(name), str(value), domain="www.freelancer.ma", path="/")
        elif isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and "name" in item and "value" in item:
                    self._client.cookies.set(
                        str(item["name"]),
                        str(item["value"]),
                        domain=item.get("domain", "www.freelancer.ma"),
                        path=item.get("path", "/"),
                    )

    def export_cookies_dict(self) -> dict[str, str]:
        """Return current session cookies as a plain dictionary."""
        try:
            return dict(self._client.cookies.items())
        except Exception:
            return {c.name: c.value for c in self._client.cookies}

    def resolve_url(self, path_or_url: str) -> str:
        """Resolve a relative path or slug to an absolute freelancer.ma URL."""
        if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
            return path_or_url
        return urljoin(self.base_url + "/", path_or_url.lstrip("/"))

    def _throttle(self) -> None:
        if self.delay <= 0:
            return
        elapsed = time.monotonic() - self._last_request_ts
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)

    def request(
        self,
        method: str,
        path_or_url: str,
        *,
        params: Optional[dict[str, Any]] = None,
        data: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
        allow_redirects: bool = True,
    ) -> Any:
        """Execute a rate-limited HTTP request and check for platform blocks."""
        url = self.resolve_url(path_or_url)
        req_headers = {
            "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        if headers:
            req_headers.update(headers)

        with self._lock:
            self._throttle()
            resp = self._client.request(
                method.upper(),
                url,
                params=params,
                data=data,
                json=json_body,
                headers=req_headers,
                timeout=self.timeout,
                allow_redirects=allow_redirects,
            )
            self._last_request_ts = time.monotonic()

        self._check_response_blocks(resp)
        return resp

    def get(self, path_or_url: str, **kwargs: Any) -> Any:
        return self.request("GET", path_or_url, **kwargs)

    def post(self, path_or_url: str, **kwargs: Any) -> Any:
        return self.request("POST", path_or_url, **kwargs)

    def _check_response_blocks(self, resp: Any) -> None:
        final_url = str(getattr(resp, "url", ""))
        status = getattr(resp, "status_code", 200)
        text = getattr(resp, "text", "") or ""

        if "/verifier-telephone" in final_url:
            raise PlatformBlockedError(
                "Account requires phone verification (/verifier-telephone). Complete verification in browser first."
            )
        if status == 403 and ("cf-turnstile" in text or "Just a moment" in text or "Attention Required!" in text):
            raise PlatformBlockedError("Cloudflare challenge/block triggered (HTTP 403). Try browser cookies or slower rate.")
        if status == 429:
            raise PlatformBlockedError("Rate limited by freelancer.ma or Cloudflare (HTTP 429).")

    def extract_csrf_token(self, html_text: str) -> Optional[str]:
        """Extract Laravel CSRF token from HTML or XSRF-TOKEN cookie."""
        for pattern in (
            r'name="_token"\s+value="([^"]+)"',
            r'<meta\s+name="csrf-token"\s+content="([^"]+)"',
            r'data-csrf="([^"]+)"',
        ):
            match = re.search(pattern, html_text)
            if match:
                return match.group(1)

        cookies = self.export_cookies_dict()
        xsrf = cookies.get("XSRF-TOKEN")
        if xsrf:
            return unquote(xsrf)
        return None
