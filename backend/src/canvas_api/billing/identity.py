"""Who counts as the same person, for one free plan allowance each."""

from __future__ import annotations

# Throwaway mailbox services: no free credits for these.
DISPOSABLE = frozenset(
    [
        "10minutemail.com",
        "guerrillamail.com",
        "mailinator.com",
        "tempmail.com",
        "temp-mail.org",
        "yopmail.com",
        "trashmail.com",
        "getnada.com",
        "sharklasers.com",
        "dispostable.com",
        "maildrop.cc",
        "throwawaymail.com",
        "fakeinbox.com",
        "mintemail.com",
        "mohmal.com",
    ]
)


def identities(email: str, phone: str) -> list[str]:
    """Keys for the person: their email without the usual ways of writing one
    mailbox twice, and their phone number. None at all: no free credits."""
    keys = [f"phone:{phone}"] if phone else []
    if email:
        local, _, domain = email.lower().partition("@")
        if domain in DISPOSABLE:
            return []
        local = local.split("+", 1)[0]
        if domain in ("gmail.com", "googlemail.com"):
            local, domain = local.replace(".", ""), "gmail.com"
        keys.insert(0, f"email:{local}@{domain}")
    return keys
