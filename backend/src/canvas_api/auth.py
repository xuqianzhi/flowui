"""Who is calling: every API request carries `Authorization: Bearer <token>`.

- Firebase ID tokens (the frontend signs in with Google or an emailed link
  through Firebase Auth) are checked against Google's published keys, for this project.
- With CANVAS_DEV_AUTH=1 (local work and tests only), "dev:<email>" is
  accepted as that user, no password.

Sign-up is open: anyone with a verified email gets in, as does an account that
has only a phone number (the frontend offers no sign-in by phone).
CANVAS_ALLOWED_EMAILS names the admins.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

import jwt

from .config import Settings
from .contract import ErrorCode
from .errors import ApiError

# Firebase's token-signing keys, as a JWK set.
FIREBASE_KEYS_URL = (
    "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"
)


@dataclass(frozen=True)
class User:
    id: str
    # "" for someone who signed up with a phone number and added no email.
    email: str
    phone: str = ""
    # When they last typed a password, code or Google sign-in (Unix time; 0
    # for the local dev sign-in).
    auth_time: float = 0


def is_admin(settings: Settings, email: str) -> bool:
    """An admin: listed in CANVAS_ALLOWED_EMAILS, local work included.
    Admins have a plan free (see billing/plans.py) and the admin-only
    models."""
    return email.lower() in settings.allowed_emails


def _unauthenticated(message: str = "sign in first") -> ApiError:
    return ApiError(401, ErrorCode.unauthenticated, message)


class Authenticator:
    def __init__(self, settings: Settings) -> None:
        self._project = settings.firebase_project_id
        self._dev = settings.dev_auth
        self._keys = (
            jwt.PyJWKClient(FIREBASE_KEYS_URL, cache_keys=True, lifespan=3600)
            if self._project
            else None
        )

    def user(self, authorization: str | None) -> User:
        """The signed-in user, or 401/403. Blocking (may fetch keys)."""
        if not authorization or not authorization.lower().startswith("bearer "):
            raise _unauthenticated()
        token = authorization[7:].strip()
        if self._dev and token.startswith("dev:"):
            email = token[4:].strip().lower()
            if "@" not in email:
                raise _unauthenticated("a dev token is dev:<email>")
            digest = hashlib.sha256(email.encode()).hexdigest()[:20]
            return User(id=f"dev-{digest}", email=email)
        if self._keys is None:
            raise _unauthenticated()
        return self._firebase_user(token)

    def _firebase_user(self, token: str) -> User:
        try:
            key = self._keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=self._project,
                issuer=f"https://securetoken.google.com/{self._project}",
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
                leeway=10,
            )
        except jwt.PyJWTError as exc:
            raise _unauthenticated("your sign-in expired or is invalid; sign in again") from exc
        if claims.get("auth_time", 0) > time.time() + 10 or not claims.get("sub"):
            raise _unauthenticated()
        email = str(claims.get("email") or "").lower()
        if not claims.get("email_verified"):
            email = ""
        phone = str(claims.get("phone_number") or "")
        if not email and not phone:
            raise ApiError(
                403,
                ErrorCode.forbidden,
                "verify your email first: open the link we sent you, then sign in again",
            )
        return User(
            id=claims["sub"],
            email=email,
            phone=phone,
            auth_time=claims.get("auth_time", 0),
        )
