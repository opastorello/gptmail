# gptmail

A small Python library for disposable email inboxes on [GPTMail](https://mail.chatgpt.org.uk).

It talks to the same endpoints the GPTMail web interface uses, so there is no API key,
no account and no browser to drive: plain HTTP through [`httpx`](https://www.python-httpx.org/).
Create an address, wait for the message, read the verification code.

```python
from gptmail import GPTMail

with GPTMail() as gm:
    box = gm.create_inbox()
    print(box.address)                      # k3v9x2m1qz7p@example-domain.tld

    code = box.wait_for_code(timeout=120)   # blocks until the email arrives
    print(code)                             # 482913
```

Looking for Go? See [gptmail-go](https://github.com/opastorello/gptmail-go).

## Contents

- [Features](#features)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Recipes](#recipes)
- [API reference](#api-reference)
- [Verification codes](#verification-codes)
- [Error handling](#error-handling)
- [Command line](#command-line)
- [How it works](#how-it-works)
- [Limitations](#limitations)
- [Development](#development)
- [Disclaimer](#disclaimer)

## Features

- **No API key.** Uses the public web endpoints; session cookie and mailbox tokens are
  obtained and refreshed automatically.
- **Over a thousand domains, always current.** The list is read from the site, so new
  domains appear on their own. Pick one, take the newest, let the library choose at
  random, or use any subdomain of a wildcard domain.
- **Blocking waits.** `wait_for` and `wait_for_code` poll for new mail with filters by
  sender, subject or a custom predicate.
- **Useful message helpers.** Plain text, HTML, headers, links and a verification-code
  extractor that ignores years, phone numbers and order numbers.
- **Attachments.** List and download them as bytes.
- **Inbox management.** Paginate through every message, delete one, clear all.
- **One dependency.** `httpx`, Python 3.10+.

## Installation

```bash
pip install git+https://github.com/opastorello/gptmail.git
```

Or install a tagged build straight from the [releases page](https://github.com/opastorello/gptmail/releases):

```bash
pip install https://github.com/opastorello/gptmail/releases/download/v0.2.0/gptmail-0.2.0-py3-none-any.whl
```

From a local checkout:

```bash
git clone https://github.com/opastorello/gptmail.git
pip install -e gptmail
```

## Quick start

```python
from gptmail import GPTMail

with GPTMail() as gm:
    box = gm.create_inbox()
    print("Use this address:", box.address)

    msg = box.wait_for(timeout=180)

    print(msg.sender)     # no-reply@service.com
    print(msg.subject)    # Confirm your account
    print(msg.code)       # 482913, or None when the email has no code
    print(msg.links)      # ['https://service.com/confirm?t=...']
    print(msg.body)       # plain text (HTML stripped when there is no text part)
```

## Recipes

### Choose the address

```python
gm.create_inbox()                              # random name, random domain
gm.create_inbox("john.doe")                    # chosen name, random domain
gm.create_inbox("john.doe", "rael.cc")         # chosen name and domain
gm.create_inbox("john.doe", "lab.icmails.bond")  # subdomain of a wildcard domain
gm.inbox("john.doe@rael.cc")                   # reopen an existing address
```

### List domains

```python
for d in gm.domains():
    print(d.name, d.added_at, "(wildcard)" if d.wildcard else "")
```

Every domain carries the date the site added it (`added_at`, UTC) and the result of its
last MX check (`mx_valid`, `mx_records`), the same data as the site's
[domains page](https://mail.chatgpt.org.uk/domains/).

### Use the newest domains

Handy when a site has already blocked the older domains.

```python
for d in gm.new_domains(days=3):          # newest first
    print(f"{d.added_at:%Y-%m-%d %H:%M}  {d.name}")

box = gm.create_inbox(domain=gm.new_domains()[0].name)
```

### Wait for a specific email

```python
msg = box.wait_for(
    timeout=300,
    sender="noreply@github.com",          # substring, case-insensitive
    subject="verify",                     # substring, case-insensitive
    match=lambda m: "token" in m.body,    # any predicate on the full message
    include_existing=False,               # only mail that arrives from now on
)
```

### Follow a confirmation link

```python
msg = box.wait_for(timeout=120, subject="activate")
link = next(u for u in msg.links if "/activate/" in u)
```

### Download attachments

```python
msg = box.wait_for(timeout=120)
for att in msg.attachments:
    with open(att.filename, "wb") as fh:
        fh.write(box.download(att))
```

### Read the whole inbox

```python
for summary in box.iter_messages():       # newest first, paginated
    full = box.get(summary)               # text, HTML, headers, attachments
    print(full.received_at, full.sender, full.subject)
```

### Use a proxy

```python
gm = GPTMail(proxy="http://user:pass@host:8080", timeout=60)
```

## API reference

### `GPTMail(base_url=..., *, timeout=30.0, proxy=None, user_agent=..., client=None)`

One session with the site. Reuse it for as many inboxes as you need; it is a context
manager and closes its HTTP connection on exit.

| Method | Returns | Description |
| --- | --- | --- |
| `domains(refresh=False)` | `list[Domain]` | Active public domains, in the site's order, cached for 10 minutes. |
| `new_domains(days=7, *, refresh=False)` | `list[Domain]` | Domains added in the last `days` days, newest first. |
| `create_inbox(local=None, domain=None)` | `Inbox` | Create or reopen an inbox, validating the domain. |
| `inbox(address)` | `Inbox` | Open an inbox by full address. |
| `close()` | `None` | Close the underlying HTTP client. |

### `Inbox`

| Member | Returns | Description |
| --- | --- | --- |
| `address` | `str` | The full email address. |
| `messages()` | `list[Message]` | Most recent page, as summaries. |
| `iter_messages()` | `Iterator[Message]` | Every message, newest first, following pagination. |
| `changes(since=None)` | `list[Message]` | Only what arrived since the last poll. |
| `get(message_or_id)` | `Message` | Full message: text, HTML, headers, attachments. |
| `download(attachment)` | `bytes` | Attachment content. |
| `wait_for(timeout=120, *, sender, subject, match, interval=3, include_existing=True)` | `Message` | Block until a matching message arrives; returns it in full. |
| `wait_for_code(timeout=120, **filters)` | `str` | Block until a message with a verification code arrives; returns the code. |
| `delete(message_or_id)` | `None` | Delete one message. |
| `clear()` | `int` | Delete everything; returns the number removed. |

### `Domain`

| Field | Type | Description |
| --- | --- | --- |
| `name` | `str` | Domain name. |
| `wildcard` | `bool` | Any subdomain works too (e.g. `lab.domain.tld`). |
| `added_at` | `datetime \| None` | When the site added the domain, UTC. |
| `mx_valid` | `bool \| None` | Result of the site's last MX check. |
| `mx_records` | `str` | MX records seen by that check. |

`added_at` and the MX fields are `None` when the site does not publish them.

### `Message`

| Field | Type | Description |
| --- | --- | --- |
| `id` | `str` | Message identifier. |
| `to` / `sender` | `str` | Recipient and sender addresses. |
| `subject` | `str` | Subject line. |
| `text` / `html` | `str` | Text and HTML parts. |
| `body` | `str` | Text part, or the HTML with tags stripped. |
| `headers` | `str` | Raw headers (full messages only). |
| `timestamp` / `received_at` | `int` / `datetime` | Arrival time: epoch seconds and UTC datetime. |
| `attachments` | `list[Attachment]` | `id`, `filename`, `content_type`, `size`, `inline`. |
| `links` | `list[str]` | Unique http(s) links, in order of appearance. |
| `code` / `codes` | `str \| None` / `list[str]` | Best verification code, and every candidate ranked. |
| `full` | `bool` | `False` for summaries returned by listings. |
| `raw` | `dict` | The original JSON from the site. |

Messages returned by `messages()`, `iter_messages()` and `changes()` are **summaries**:
flattened text, no HTML, no attachment list. Call `get()` for the complete message.
`wait_for()` already returns complete messages.

## Verification codes

`Message.code` returns the most likely verification code, or `None`. A number only
qualifies when it sits next to a keyword such as *code*, *OTP*, *PIN*, *password*,
*token* or *verify* (English, Portuguese, Chinese and Russian keywords are recognised).

| Email content | `code` |
| --- | --- |
| `Your verification code is 482913` | `482913` |
| `OTP: 830 114` | `830114` |
| `Enter this code: 123-456` | `123456` |
| `G-582931 is your verification code` | `582931` |
| `© 2026 Acme. Call 0800 555 1234.` | `None` |
| `Order 20261205. Your verification code: 4471` | `4471` |

Years, phone numbers, order and reference numbers are ranked down. If a sender ships the
code with no keyword around it, `code` is `None`; `codes` still lists every 4 to 8 digit
candidate, most likely first.

## Error handling

Every exception derives from `GPTMailError` and carries `.status` (HTTP status, when
there is one) and `.payload` (the JSON body returned by the site).

| Exception | Raised when |
| --- | --- |
| `WaitTimeout` | `wait_for` / `wait_for_code` ran out of time. |
| `AccessDenied` | The mailbox was refused: private domain, rejected token. |
| `RateLimited` | HTTP 429. `.retry_after` holds the suggested delay in seconds. |
| `VerificationRequired` | The site demanded a browser challenge that plain HTTP cannot pass. |
| `GPTMailError` | Anything else, including unsupported domains and invalid names. |

```python
from gptmail import GPTMail, WaitTimeout, RateLimited

with GPTMail() as gm:
    box = gm.create_inbox()
    try:
        code = box.wait_for_code(timeout=60)
    except WaitTimeout:
        code = None
    except RateLimited as e:
        print("slow down for", e.retry_after, "seconds")
```

## Command line

Installing the package also installs a `gptmail` command (`python -m gptmail` works too).

```bash
gptmail domains                               # list domains with the date each was added; "(*.)" marks wildcard ones
gptmail domains --new 3                       # only domains added in the last 3 days, newest first
gptmail new                                   # create a random inbox
gptmail new --newest                          # create an inbox on the newest domain
gptmail new --local john.doe --domain rael.cc
gptmail list john.doe@rael.cc                 # list every message
gptmail wait john.doe@rael.cc --timeout 180   # print the next message and its code
```

## How it works

The library replays the three steps the web page performs:

1. `POST /api/browser-verification` with `{}` sets the `gm_browser_verified` cookie,
   valid for 24 hours.
2. `POST /api/inbox-token` with `{"email": ...}` returns a mailbox token valid for
   10 minutes. The site requires the cookie plus same-origin `Origin` / `Referer` headers.
3. Every mailbox call carries the token in the `x-inbox-token` header:

| Endpoint | Purpose |
| --- | --- |
| `GET /api/domains/public` | Domain list |
| `GET /api/domains/status` | Added date and MX check of every domain |
| `GET /api/emails?email=` | Inbox listing (paginated with `before_timestamp` / `before_id`) |
| `GET /api/emails/changes?email=&since=` | Incremental updates |
| `GET /api/email/{id}?email=` | Full message |
| `GET /api/email/{id}/attachments/{attachment_id}?email=` | Attachment download |
| `DELETE /api/email/{id}?email=` | Delete one message |
| `DELETE /api/emails/clear?email=` | Clear the inbox |

Cookie and tokens are renewed transparently, including a retry when a token is rejected
mid-request.

## Limitations

- **Receive only.** GPTMail does not send email.
- **Inboxes are not private.** There is no password: anyone who knows an address can read
  its mail. Use random names and never rely on these inboxes for anything sensitive.
- **Mail expires** according to the site's retention policy.
- **Unofficial endpoints.** They belong to the web interface and may change without notice.
- **Not thread-safe.** Use one `GPTMail` instance per thread.
- **Synchronous only.** There is no asyncio client.

## Development

```bash
git clone https://github.com/opastorello/gptmail.git
cd gptmail
python -m venv .venv
.venv/bin/pip install -e .          # Windows: .venv\Scripts\pip install -e .
```

Two test scripts are included:

```bash
python tests/test_codes.py    # offline: verification-code extraction cases
python tests/test_domains.py  # offline: domain details and new_domains on a fake site
python tests/live_test.py     # live: full round trip against the real site
```

The live test creates an inbox, delivers a message straight to the GPTMail MX
(`email.chatgpt.org.uk:25`), reads it back, downloads the attachment, forces a token
refresh and cleans up. It needs outbound access to port 25.

```
src/gptmail/
  client.py     GPTMail and Inbox
  models.py     Message, Attachment, Domain, code and link extraction
  errors.py     exception hierarchy
  __main__.py   command-line interface
tests/
  test_codes.py   offline tests: verification codes
  test_domains.py offline tests: domain list
  live_test.py  end-to-end test
```

## Disclaimer

This is an unofficial project, not affiliated with or endorsed by GPTMail. It relies on
endpoints that are not a documented public API. Use it responsibly, keep request rates
low, and respect the service's terms of use. If you need guaranteed stability, use the
official API offered by the service.
