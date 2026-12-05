from .client import GPTMail, Inbox
from .errors import AccessDenied, GPTMailError, RateLimited, VerificationRequired, WaitTimeout
from .models import Attachment, Domain, Message

__all__ = [
    "GPTMail",
    "Inbox",
    "Message",
    "Attachment",
    "Domain",
    "GPTMailError",
    "AccessDenied",
    "RateLimited",
    "VerificationRequired",
    "WaitTimeout",
]
__version__ = "0.2.0"
