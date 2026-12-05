"""Live end-to-end test against the site: create an inbox, deliver an email through
the MX, read it back, download the attachment, refresh the token, delete.

    python tests/live_test.py

The delivery step needs outbound access to port 25.
"""
import smtplib
import sys
from email.message import EmailMessage

from gptmail import GPTMail, WaitTimeout

MX = "email.chatgpt.org.uk"


def deliver(to: str) -> None:
    m = EmailMessage()
    m["From"] = "Test <probe@example.org>"
    m["To"] = to
    m["Subject"] = "Your verification code is 482913"
    m.set_content("Hello,\n\nYour code is 482913.\nLink: https://example.org/verify?t=abc123\n")
    m.add_alternative(
        '<p>Your code is <b>482913</b>.</p><a href="https://example.org/verify?t=abc123">Verify</a>',
        subtype="html",
    )
    m.add_attachment(b"test content", maintype="text", subtype="plain", filename="note.txt")
    with smtplib.SMTP(MX, 25, timeout=20) as s:
        s.ehlo("probe.example.org")
        s.send_message(m)


def main() -> int:
    with GPTMail() as gm:
        domains = gm.domains()
        assert domains, "empty domain list"
        print(f"domains: {len(domains)} ({sum(d.wildcard for d in domains)} wildcard, "
              f"{sum(d.added_at is not None for d in domains)} with added date, "
              f"{sum(bool(d.mx_valid) for d in domains)} with valid MX)")
        assert sum(d.added_at is not None for d in domains) >= len(domains) // 2, "added dates missing"
        recent = gm.new_domains(30)
        assert all(a.added_at >= b.added_at for a, b in zip(recent, recent[1:])), "new_domains is not newest first"
        if recent:
            print(f"added in the last 30 days: {len(recent)}, newest: {recent[0].name} ({recent[0].added_at:%Y-%m-%d %H:%M} UTC)")
            gm.create_inbox(domain=recent[0].name).messages()

        box = gm.create_inbox(domain=domains[0].name)
        print("inbox:", box.address)
        assert box.messages() == []

        try:
            box.wait_for(timeout=4)
            raise AssertionError("expected a timeout")
        except WaitTimeout:
            print("timeout on empty inbox: ok")

        deliver(box.address)
        msg = box.wait_for(timeout=90, sender="example.org", include_existing=True)
        print("received:", msg.subject, "| code:", msg.code, "| links:", msg.links)
        assert msg.full and msg.code == "482913"
        assert "https://example.org/verify?t=abc123" in msg.links
        assert msg.html and msg.attachments and msg.attachments[0].filename == "note.txt"
        assert box.download(msg.attachments[0]) == b"test content"
        assert [m.id for m in box.iter_messages()] == [msg.id]

        gm._tokens.clear()  # force a fresh mailbox token
        assert box.get(msg.id).id == msg.id
        gm._tokens[box.address] = ("invalid-token", 9e12)  # rejected token -> refreshed transparently
        assert len(box.messages()) == 1

        box.delete(msg)
        assert box.messages() == []
        assert box.clear() == 0
        print("delete/clear: ok")

        sub = next((d for d in domains if d.wildcard), None)
        if sub:
            sbox = gm.create_inbox("test", f"lab.{sub.name}")
            print("subdomain:", sbox.address, "->", len(sbox.messages()), "messages")
    print("ALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
