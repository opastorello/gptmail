"""Client for GPTMail (https://mail.chatgpt.org.uk) built on the same endpoints the
web interface calls. It does not use the official API and needs no API key.

How the site works:
  1. POST /api/browser-verification {}  -> gm_browser_verified cookie (24 h)
  2. POST /api/inbox-token {email}      -> mailbox token (10 min); needs the cookie + Origin
  3. GET  /api/emails?email=...         -> sent with the x-inbox-token header
"""
from __future__ import annotations

import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterator
from urllib.parse import quote

import httpx

from .errors import AccessDenied, GPTMailError, RateLimited, VerificationRequired, WaitTimeout
from .models import Attachment, Domain, Message, _utc

BASE_URL = "https://mail.chatgpt.org.uk"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0"
_LOCAL_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")
_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"


class GPTMail:
    """A session with the site. Reuse one instance for as many inboxes as you need.

        with GPTMail() as gm:
            box = gm.create_inbox()
            print(box.address)
            msg = box.wait_for(timeout=120)
            print(msg.code)
    """

    def __init__(
        self,
        base_url: str = BASE_URL,
        *,
        timeout: float = 30.0,
        proxy: str | None = None,
        user_agent: str = USER_AGENT,
        client: httpx.Client | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self._http = client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            proxy=proxy,
            follow_redirects=True,
            headers={
                "User-Agent": user_agent,
                "Accept": "application/json, text/plain, */*",
                "Origin": self.base_url,
                "Referer": f"{self.base_url}/",
            },
        )
        self._verified_until = 0.0
        self._tokens: dict[str, tuple[str, float]] = {}
        self._domains: list[Domain] | None = None
        self._domains_at = 0.0

    # ---------------------------------------------------------- plumbing
    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "GPTMail":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @staticmethod
    def _payload(r: httpx.Response) -> dict:
        try:
            data = r.json()
        except ValueError:
            data = None
        return data if isinstance(data, dict) else {}

    def _raise(self, r: httpx.Response, payload: dict | None = None) -> None:
        payload = self._payload(r) if payload is None else payload
        msg = str(payload.get("error") or payload.get("message") or f"HTTP {r.status_code}")
        kw = {"status": r.status_code, "payload": payload}
        if r.status_code == 429:
            ra = r.headers.get("retry-after", "")
            raise RateLimited(msg, retry_after=float(ra) if ra.replace(".", "", 1).isdigit() else None, **kw)
        if r.status_code in (401, 403):
            raise AccessDenied(msg, **kw)
        raise GPTMailError(msg, **kw)

    def _json(self, r: httpx.Response) -> dict:
        payload = self._payload(r)
        if r.status_code >= 400 or payload.get("success") is False:
            self._raise(r, payload)
        return payload

    def _verify_browser(self, force: bool = False) -> None:
        if not force and time.time() < self._verified_until - 60:
            return
        r = self._http.post("/api/browser-verification", json={})
        payload = self._payload(r)
        if r.status_code == 429:
            self._raise(r, payload)
        expires = float((payload.get("data") or {}).get("expires_at") or 0)
        if r.status_code >= 400 or not payload.get("success") or expires <= time.time():
            raise VerificationRequired(
                str(payload.get("error") or "the site requires a browser check (Turnstile)"),
                status=r.status_code,
                payload=payload,
            )
        self._verified_until = expires

    def _token(self, email: str, force: bool = False) -> str:
        cached = self._tokens.get(email)
        if cached and not force and time.time() < cached[1] - 30:
            return cached[0]
        self._verify_browser()
        r = self._http.post("/api/inbox-token", json={"email": email})
        if r.status_code == 403:  # verification cookie expired or was rejected
            self._verify_browser(force=True)
            r = self._http.post("/api/inbox-token", json={"email": email})
        auth = self._json(r).get("auth") or {}
        token = auth.get("token") or ""
        if not token:
            raise AccessDenied("the site returned no token for this mailbox", status=r.status_code)
        self._tokens[email] = (token, float(auth.get("expires_at") or time.time() + 300))
        return token

    def _inbox_request(self, method: str, url: str, email: str, **kw) -> httpx.Response:
        r = self._http.request(method, url, headers={"x-inbox-token": self._token(email)}, **kw)
        if r.status_code in (401, 403):  # token expired mid-flight
            r = self._http.request(method, url, headers={"x-inbox-token": self._token(email, force=True)}, **kw)
        return r

    # ----------------------------------------------------------- domains
    def domains(self, refresh: bool = False) -> list[Domain]:
        """Active public domains, in the site's order. Cached for 10 minutes.

        The list is read from the site on every refresh, so domains it adds
        show up here on their own. Each one carries the date it was added and
        its MX status, the same data as https://mail.chatgpt.org.uk/domains/.
        """
        if self._domains is None or refresh or time.time() - self._domains_at > 600:
            data = self._json(self._http.get("/api/domains/public")).get("data") or {}
            wild = {s.get("domain"): bool(s.get("wildcard")) for s in data.get("subdomains") or []}
            status = self._domain_status()
            domains = []
            for d in data.get("domains") or []:
                if not d.get("is_active") or (d.get("visibility") or "public") != "public":
                    continue
                s = status.get(d["domain_name"].lower(), {})
                domains.append(Domain(
                    d["domain_name"].lower(),
                    wild.get(d["domain_name"], False),
                    _utc(s.get("created_at") or d.get("created_at")),
                    bool(s["mx_valid"]) if s.get("mx_valid") is not None else None,
                    str(s.get("mx_records") or ""),
                ))
            self._domains = domains
            self._domains_at = time.time()
        return self._domains

    def _domain_status(self) -> dict[str, dict]:
        """Per-domain details (added date, MX check). Best effort: {} if the site refuses."""
        try:
            data = self._json(self._http.get("/api/domains/status")).get("data") or {}
        except (GPTMailError, httpx.HTTPError):
            return {}
        return {str(d.get("domain_name") or "").lower(): d for d in data.get("domains") or []}

    def new_domains(self, days: float = 7, *, refresh: bool = False) -> list[Domain]:
        """Domains the site added in the last `days` days, newest first.

            box = gm.create_inbox(domain=gm.new_domains()[0].name)
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        recent = [d for d in self.domains(refresh) if d.added_at and d.added_at >= cutoff]
        return sorted(recent, key=lambda d: d.added_at, reverse=True)

    def _check_domain(self, domain: str) -> str:
        domain = domain.strip().lower().lstrip("@")
        for d in self.domains():
            if domain == d.name or (d.wildcard and domain.endswith("." + d.name)):
                return domain
        raise GPTMailError(f"domain not supported by the site: {domain}")

    # ----------------------------------------------------------- inboxes
    def create_inbox(self, local: str | None = None, domain: str | None = None) -> "Inbox":
        """Create (or reopen) an inbox. With no arguments, both parts are random.

        `domain` may be a listed domain or any subdomain of a wildcard domain.
        The site has no sign-up: anyone who knows the address opens the same inbox.
        """
        if local is None:
            local = "".join(secrets.choice(_ALPHABET) for _ in range(12))
        local = local.strip().lower()
        if not _LOCAL_RE.match(local):
            raise GPTMailError("invalid local part: use 1 to 64 letters, digits, dots, underscores or hyphens")
        domain = self._check_domain(domain) if domain else secrets.choice(self.domains()).name
        return self.inbox(f"{local}@{domain}")

    def inbox(self, address: str) -> "Inbox":
        """Open an inbox by full address, without checking the domain against the list."""
        address = address.strip().lower()
        self._token(address)
        return Inbox(self, address)


class Inbox:
    def __init__(self, client: GPTMail, address: str):
        self._c = client
        self.address = address
        self._q = quote(address, safe="")
        self._cursor = 0

    def __repr__(self) -> str:
        return f"Inbox({self.address!r})"

    def __str__(self) -> str:
        return self.address

    def messages(self) -> list[Message]:
        """Most recent page of the inbox (summaries; call `get` for the full content)."""
        data = self._c._json(self._c._inbox_request("GET", f"/api/emails?email={self._q}", self.address))["data"]
        self._cursor = int(data.get("cursor") or self._cursor)
        return [Message.from_api(e) for e in data.get("emails") or []]

    def iter_messages(self) -> Iterator[Message]:
        """Every message, newest first, following pagination."""
        url = f"/api/emails?email={self._q}"
        while True:
            data = self._c._json(self._c._inbox_request("GET", url, self.address))["data"]
            emails = data.get("emails") or []
            for e in emails:
                yield Message.from_api(e)
            if not emails or not data.get("has_more"):
                return
            last = emails[-1]
            url = (
                f"/api/emails?email={self._q}&before_timestamp={last['timestamp']}"
                f"&before_id={quote(str(last['id']), safe='')}"
            )

    def changes(self, since: int | None = None) -> list[Message]:
        """Messages that arrived since `since` (epoch seconds); defaults to the last poll."""
        since = self._cursor if since is None else since
        r = self._c._inbox_request(
            "GET", f"/api/emails/changes?email={self._q}&since={max(int(since) - 1, 0)}", self.address
        )
        data = self._c._json(r)["data"]
        self._cursor = int(data.get("cursor") or self._cursor)
        return [Message.from_api(e) for e in data.get("emails") or []]

    def get(self, message: Message | str) -> Message:
        """Full message: text, HTML, headers and attachments."""
        mid = message.id if isinstance(message, Message) else message
        r = self._c._inbox_request(
            "GET", f"/api/email/{quote(mid, safe='')}?email={self._q}&include_raw=0", self.address
        )
        return Message.from_api(self._c._json(r)["data"], full=True)

    def download(self, attachment: Attachment) -> bytes:
        """Raw bytes of an attachment."""
        r = self._c._inbox_request("GET", attachment.download_url, self.address)
        if r.status_code >= 400:
            self._c._raise(r)
        return r.content

    def delete(self, message: Message | str) -> None:
        """Delete one message."""
        mid = message.id if isinstance(message, Message) else message
        self._c._json(
            self._c._inbox_request("DELETE", f"/api/email/{quote(mid, safe='')}?email={self._q}", self.address)
        )

    def clear(self) -> int:
        """Delete every message. Returns how many were removed."""
        total = 0
        for _ in range(50):
            r = self._c._inbox_request("DELETE", f"/api/emails/clear?email={self._q}", self.address)
            data = self._c._json(r).get("data") or {}
            total += int(data.get("count") or 0)
            if not data.get("has_more"):
                break
        return total

    def wait_for(
        self,
        timeout: float = 120.0,
        *,
        sender: str | None = None,
        subject: str | None = None,
        match: Callable[[Message], bool] | None = None,
        interval: float = 3.0,
        include_existing: bool = True,
    ) -> Message:
        """Wait for a message and return it in full.

        sender / subject: substring that must be present (case-insensitive).
        match: free-form predicate, applied to the full message.
        include_existing=False ignores whatever was already in the inbox at call time.
        Raises WaitTimeout when nothing matches before `timeout` seconds.
        """
        deadline = time.monotonic() + timeout
        seen: set[str] = set()
        batch = self.messages()
        if not include_existing:
            seen.update(m.id for m in batch)
            batch = []
        while True:
            for m in sorted(batch, key=lambda m: m.timestamp):
                if m.id in seen:
                    continue
                seen.add(m.id)
                if sender and sender.lower() not in m.sender.lower():
                    continue
                if subject and subject.lower() not in m.subject.lower():
                    continue
                full = self.get(m)
                if match is None or match(full):
                    return full
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WaitTimeout(f"no matching message in {self.address} after {timeout:.0f}s")
            pause = min(interval, remaining)
            try:
                time.sleep(pause)
                batch = self.changes()
            except RateLimited as e:
                time.sleep(min(e.retry_after or 10.0, max(deadline - time.monotonic(), 0)))
                batch = []

    def wait_for_code(self, timeout: float = 120.0, **kw) -> str:
        """Shortcut: wait for a message carrying a verification code and return the code."""
        user_match = kw.pop("match", None)
        msg = self.wait_for(
            timeout, match=lambda m: m.code is not None and (user_match is None or user_match(m)), **kw
        )
        return msg.code  # type: ignore[return-value]
