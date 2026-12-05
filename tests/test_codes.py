"""Offline tests for verification-code extraction. No network access.

    python tests/test_codes.py      # prints one line per case
    pytest tests/test_codes.py

Some fixtures are deliberately written in Portuguese: they exercise the
non-English keywords the extractor recognises.
"""
import sys

from gptmail import Message

CASES = [
    # (subject, text, html, expected code)
    ("Your verification code is 482913", "Hello,\n\nYour code is 482913.", "", "482913"),
    ("Order 20261205 confirmed", "", "<p>Order 20261205. Your verification code: 4471</p>", "4471"),
    ("Your OTP", "", "<p>Use 55-1234 as ref. OTP: <span>830 114</span></p>", "830114"),
    ("Verify your email", "Enter this code: 123-456 to continue. (c) 2025 Acme Inc.", "", "123456"),
    ("731905 is your verification code", "Hi, thanks for signing up in 2026!", "", "731905"),
    ("Your code", "G-582931 is your verification code", "", "582931"),
    ("Welcome", "Thanks for joining us in 2026. Call 0800 555 1234.", "", None),
    ("Account Activation", "Account activation link: https://example.org/activate/70a1979add6a4b95af566009b5d33196", "", None),
    ("Weekly news", "Check out 1500 offers. 12345 Main Street, ZIP 01310-100.", "", None),
    ("Access", "Access token: 77120934. Do not share it.", "", "77120934"),
    ("Code", "", "<table><tr><td>Code</td></tr><tr><td><h1>0042</h1></td></tr></table><p>Expires in 15 minutes</p>", "0042"),
    # Portuguese fixtures (keywords: código, senha, pedido)
    ("Confirmação de cadastro", "", "<div>© 2026 Empresa Ltda. Atendimento 0800 123 4567.</div>"
     "<p>Olá João, seu código de verificação é <b>918273</b>. Válido por 10 minutos.</p>", "918273"),
    ("Login", "Sua senha temporária: 90817263\nPedido 1234567", "", "90817263"),
    ("Aviso", "Ligue 0800 7001 para falar com o suporte. Código de cliente no app.", "", None),
]


def _message(subject: str, text: str, html: str) -> Message:
    return Message.from_api({"id": "x", "subject": subject, "content": text, "html_content": html})


def test_codes():
    bad = []
    for subject, text, html, want in CASES:
        m = _message(subject, text, html)
        if m.code != want:
            bad.append((subject, want, m.code, m._ranked_codes()))
    assert not bad, bad


if __name__ == "__main__":
    failed = 0
    for subject, text, html, want in CASES:
        m = _message(subject, text, html)
        ok = m.code == want
        failed += not ok
        print("ok  " if ok else "FAIL", f"{subject!r:42} expected={want} got={m.code} {m._ranked_codes()}")
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    sys.exit(1 if failed else 0)
