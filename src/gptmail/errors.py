class GPTMailError(Exception):
    """Error returned by the site, or an unexpected response."""

    def __init__(self, message: str, status: int | None = None, payload: dict | None = None):
        super().__init__(message)
        self.status = status
        self.payload = payload or {}


class VerificationRequired(GPTMailError):
    """The site asked for a browser check (Turnstile) that plain HTTP cannot pass."""


class AccessDenied(GPTMailError):
    """Mailbox refused: private domain, rejected token or unsupported address."""


class RateLimited(GPTMailError):
    """HTTP 429. `retry_after` holds the delay suggested by the site, in seconds, if any."""

    def __init__(self, message: str, retry_after: float | None = None, **kw):
        super().__init__(message, **kw)
        self.retry_after = retry_after


class WaitTimeout(GPTMailError):
    """No message matching the filters arrived before the timeout."""
