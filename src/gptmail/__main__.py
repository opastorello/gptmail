"""Command-line access:

    python -m gptmail domains
    python -m gptmail new [--local NAME] [--domain DOMAIN]
    python -m gptmail list ADDRESS
    python -m gptmail wait ADDRESS [--timeout 120]
"""
from __future__ import annotations

import argparse
import sys

from . import GPTMail, GPTMailError


def main() -> int:
    p = argparse.ArgumentParser(prog="gptmail", description="Disposable GPTMail inboxes from the terminal.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("domains", help="list the available domains")
    n = sub.add_parser("new", help="create an inbox and print its address")
    n.add_argument("--local", help="name before the @ (random if omitted)")
    n.add_argument("--domain", help="domain to use (random if omitted)")
    l = sub.add_parser("list", help="list every message in an inbox")
    l.add_argument("address")
    w = sub.add_parser("wait", help="wait for the next message and print it")
    w.add_argument("address")
    w.add_argument("--timeout", type=float, default=120, help="seconds to wait (default: 120)")
    a = p.parse_args()

    try:
        with GPTMail() as gm:
            if a.cmd == "domains":
                for d in gm.domains():
                    print(d.name + ("  (*.)" if d.wildcard else ""))
            elif a.cmd == "new":
                print(gm.create_inbox(a.local, a.domain).address)
            elif a.cmd == "list":
                for m in gm.inbox(a.address).iter_messages():
                    print(f"{m.received_at:%Y-%m-%d %H:%M:%S}  {m.sender}  {m.subject}  [{m.id}]")
            elif a.cmd == "wait":
                m = gm.inbox(a.address).wait_for(a.timeout)
                print(f"From: {m.sender}\nSubject: {m.subject}\nCode: {m.code}\n\n{m.body}")
    except GPTMailError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
