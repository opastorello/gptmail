from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import unescape

_CODE_RE = re.compile(r"(?<![\w/=&?.])(?<!\d-)(\d{4,8})(?![\w-])")
_SPLIT_RE = re.compile(r"(?<![\w-])(\d{3})[ -](\d{3})(?![\w-])")
_KEYWORD_RE = re.compile(
    r"c[oó]digo|code|otp|pin\b|passcode|verifica|verify|senha|password|token|验证码|驗證碼|код", re.I
)
_NOISE_RE = re.compile(r"pedido|order|ref\b|refer|invoice|fatura|protocolo|n[º°o]\.?\s*$|#\s*$|tel|fone|phone|0800", re.I)
_LINK_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
_HREF_RE = re.compile(r"href\s*=\s*[\"']([^\"']+)[\"']", re.I)
_TAG_RE = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class Domain:
    name: str
    wildcard: bool = False  # True: any subdomain works (e.g. x.domain.tld)
    added_at: datetime | None = None  # when the site added the domain (UTC); None if unknown
    mx_valid: bool | None = None  # result of the site's last MX check; None if unknown
    mx_records: str = ""  # MX records seen by that check, e.g. "10 email.gravityengine.cc"

    def __str__(self) -> str:
        return self.name


def _utc(value: object) -> datetime | None:
    """Parse the site's "YYYY-MM-DD HH:MM:SS" timestamps, which are in UTC."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip().replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@dataclass(frozen=True)
class Attachment:
    id: str
    filename: str
    content_type: str
    size: int
    inline: bool
    content_id: str
    download_url: str


@dataclass
class Message:
    id: str
    to: str
    sender: str
    subject: str
    text: str
    html: str
    has_html: bool
    timestamp: int
    attachment_count: int
    headers: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    full: bool = False  # False: came from a listing (flattened text, no HTML/attachments)
    raw: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, d: dict, full: bool = False) -> "Message":
        return cls(
            id=d.get("id", ""),
            to=d.get("email_address", ""),
            sender=d.get("from_address", ""),
            subject=d.get("subject") or "",
            text=d.get("content") or "",
            html=d.get("html_content") or "",
            has_html=bool(d.get("has_html")),
            timestamp=int(d.get("timestamp") or 0),
            attachment_count=int(d.get("attachment_count") or 0),
            headers=d.get("headers") or "",
            attachments=[
                Attachment(
                    id=a.get("id", ""),
                    filename=a.get("filename") or "attachment",
                    content_type=a.get("content_type") or "application/octet-stream",
                    size=int(a.get("size") or 0),
                    inline=bool(a.get("inline")),
                    content_id=a.get("content_id") or "",
                    download_url=a.get("download_url") or "",
                )
                for a in d.get("attachments") or []
            ],
            full=full,
            raw=d,
        )

    @property
    def received_at(self) -> datetime:
        """Arrival time as a timezone-aware UTC datetime."""
        return datetime.fromtimestamp(self.timestamp, tz=timezone.utc)

    @property
    def body(self) -> str:
        """Plain text; for HTML-only messages, the HTML with tags stripped."""
        if self.text.strip():
            return self.text
        return unescape(_TAG_RE.sub(" ", self.html))

    @property
    def links(self) -> list[str]:
        """Unique http(s) links found in the HTML and text parts, in order."""
        found = [unescape(u) for u in _HREF_RE.findall(self.html)]
        found += _LINK_RE.findall(self.text)
        out: list[str] = []
        for u in found:
            u = u.rstrip(".,;")
            if u.startswith("http") and u not in out:
                out.append(u)
        return out

    def _ranked_codes(self) -> list[tuple[int, str]]:
        text = f"{self.subject}\n{self.body}"
        best: dict[str, tuple[int, int]] = {}  # value -> (score, position)

        def near_kw(start: int, end: int) -> int:
            before = _KEYWORD_RE.search(text[max(0, start - 60):start]) is not None
            after = _KEYWORD_RE.search(text[end:end + 30]) is not None
            return 10 if before else 5 if after else 0

        def add(value: str, score: int, pos: int) -> None:
            if value not in best or score > best[value][0]:
                best[value] = (score, pos)

        taken: list[tuple[int, int]] = []
        for m in _SPLIT_RE.finditer(text):  # "830 114" / "830-114": only counts right after a keyword
            if near_kw(m.start(), m.end()) == 10:
                add(m.group(1) + m.group(2), 13, m.start())
                taken.append(m.span())

        for m in _CODE_RE.finditer(text):
            s, e = m.span(1)
            if any(a <= s < b for a, b in taken):
                continue
            v = m.group(1)
            score = near_kw(s, e) + (3 if len(v) == 6 else 1)
            if len(v) == 4 and 1900 <= int(v) <= 2099:
                score -= 6  # a year
            if v.startswith("0800") or _NOISE_RE.search(text[max(0, s - 15):s]):
                score -= 6  # order number, phone, reference
            if re.search(r"\d[ .()-]{1,2}$", text[max(0, s - 3):s]) or re.match(r"[ .()-]{1,2}\d", text[e:e + 3]):
                score -= 4  # fragment of a longer number (phone, card)
            add(v, score, s)

        return [(sc, v) for v, (sc, pos) in sorted(best.items(), key=lambda kv: (-kv[1][0], kv[1][1]))]

    @property
    def codes(self) -> list[str]:
        """Code candidates (4 to 8 digits) from subject and body, most likely first."""
        return [v for _, v in self._ranked_codes()]

    @property
    def code(self) -> str | None:
        """Most likely verification code, or None.

        Only returns a number that sits next to a word such as "code", "OTP", "PIN",
        "password" or "token" (English, Portuguese, Chinese and Russian keywords are
        recognised). Years, phone numbers and order numbers are discarded. For every
        candidate, including those with no keyword nearby, use `codes`.
        """
        ranked = self._ranked_codes()
        return ranked[0][1] if ranked and ranked[0][0] > 5 else None
