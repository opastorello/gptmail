"""Offline tests for the domain list: run with `python tests/test_domains.py`."""
import json
import sys
from datetime import datetime, timedelta, timezone

import httpx

from gptmail import GPTMail

NOW = datetime.now(timezone.utc)


def stamp(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


PUBLIC = {"success": True, "data": {
    "domains": [
        {"domain_name": "Old.Example", "is_active": 1, "visibility": "public", "created_at": ""},
        {"domain_name": "fresh.example", "is_active": 1, "visibility": "public", "created_at": ""},
        {"domain_name": "fresher.example", "is_active": 1, "visibility": "public", "created_at": ""},
        {"domain_name": "nodate.example", "is_active": 1, "visibility": "public", "created_at": ""},
        {"domain_name": "off.example", "is_active": 0, "visibility": "public", "created_at": ""},
        {"domain_name": "mine.example", "is_active": 1, "visibility": "private", "created_at": ""},
    ],
    "subdomains": [{"domain": "fresh.example", "wildcard": True}],
}}
STATUS = {"success": True, "data": {"domains": [
    {"domain_name": "old.example", "created_at": stamp(90), "mx_valid": 1, "mx_records": "10 mx.example"},
    {"domain_name": "fresh.example", "created_at": stamp(2), "mx_valid": 1, "mx_records": "10 mx.example"},
    {"domain_name": "fresher.example", "created_at": stamp(0.5), "mx_valid": 0, "mx_records": ""},
    {"domain_name": "off.example", "created_at": stamp(0.1), "mx_valid": 0, "mx_records": ""},
]}}


def client(status_ok: bool = True) -> tuple[GPTMail, list[str]]:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path == "/api/domains/public":
            return httpx.Response(200, json=PUBLIC)
        if req.url.path == "/api/domains/status":
            return httpx.Response(200, json=STATUS) if status_ok else httpx.Response(500, text="boom")
        return httpx.Response(404, json={"success": False, "error": "nope"})

    http = httpx.Client(base_url="https://x.test", transport=httpx.MockTransport(handler))
    return GPTMail("https://x.test", client=http), calls


def test_details_are_attached() -> None:
    gm, calls = client()
    ds = {d.name: d for d in gm.domains()}
    assert list(ds) == ["old.example", "fresh.example", "fresher.example", "nodate.example"], list(ds)
    assert ds["fresh.example"].wildcard and not ds["old.example"].wildcard
    assert ds["old.example"].mx_valid is True and ds["old.example"].mx_records == "10 mx.example"
    assert ds["fresher.example"].mx_valid is False
    assert ds["nodate.example"].added_at is None and ds["nodate.example"].mx_valid is None
    assert ds["fresh.example"].added_at.tzinfo is timezone.utc
    assert abs((ds["fresh.example"].added_at - (NOW - timedelta(days=2))).total_seconds()) < 2
    gm.domains()
    assert calls == ["/api/domains/public", "/api/domains/status"], calls  # cached


def test_new_domains() -> None:
    gm, _ = client()
    assert [d.name for d in gm.new_domains()] == ["fresher.example", "fresh.example"]
    assert [d.name for d in gm.new_domains(1)] == ["fresher.example"]
    assert [d.name for d in gm.new_domains(365)] == ["fresher.example", "fresh.example", "old.example"]
    assert gm.new_domains(0.01) == []


def test_status_failure_is_not_fatal() -> None:
    gm, _ = client(status_ok=False)
    ds = gm.domains()
    assert len(ds) == 4 and all(d.added_at is None and d.mx_valid is None for d in ds)
    assert gm.new_domains() == []


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                failed += 1
                print("FAIL", name, repr(e))
    sys.exit(1 if failed else 0)
