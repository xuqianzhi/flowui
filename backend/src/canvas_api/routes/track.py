"""What the browser tells the server about analytics and ads (frontend/src/analytics):
that the person accepted or declined the ad cookies, and that they just
signed up, for Meta's Conversions API (see ads.py). Never in the API contract:
only our own pages call it."""

from __future__ import annotations

import json
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import Field, model_validator

from ..ads import signup_event_id
from ..contract.common import ContractModel
from ..deps import SettingsDep, StoreDep, UserDep
from ..store import now

router = APIRouter(prefix="/track", tags=["tracking"])

# A signup is reported only for an account this new.
NEW_ACCOUNT = timedelta(days=1)


class Source(ContractModel):
    """The campaign tags of the link a visitor came by."""

    utm_source: str = Field(default="", max_length=200)
    utm_medium: str = Field(default="", max_length=200)
    utm_campaign: str = Field(default="", max_length=200)
    utm_content: str = Field(default="", max_length=200)
    utm_term: str = Field(default="", max_length=200)
    fbclid: str = Field(default="", max_length=500)


class AdContext(ContractModel):
    fbp: str = Field(default="", max_length=200)
    fbc: str = Field(default="", max_length=500)
    source: Source = Field(default_factory=Source)
    url: str = Field(default="", max_length=500)


class Consent(AdContext):
    granted: bool
    decision_at: int | None = Field(default=None, ge=0, le=9_007_199_254_740_991)


def _source(body: AdContext) -> str:
    tags = {k: v for k, v in body.source.model_dump().items() if v}
    return json.dumps(tags) if tags else ""


def _client_ip(request: Request) -> str:
    # Behind Firebase Hosting and Cloud Run the caller is the first address.
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


@router.post("/consent", status_code=204, include_in_schema=False)
def ad_consent(body: Consent, user: UserDep, store: StoreDep) -> None:
    if not store.set_ad_consent(
        user.id, body.granted, body.fbp, body.fbc, _source(body), body.decision_at
    ):
        raise HTTPException(409, "Superseded consent")


@router.post("/signup", status_code=204, include_in_schema=False)
def signup(
    body: AdContext,
    request: Request,
    background: BackgroundTasks,
    response: Response,
    user: UserDep,
    store: StoreDep,
    settings: SettingsDep,
) -> None:
    """A new account, from someone who accepted the ad cookies (the page only
    calls this then). Reported to Meta once, in the background."""
    if not store.claim_ad_signup(
        user.id, body.fbp, body.fbc, _source(body), now() - NEW_ACCOUNT
    ):
        return
    response.headers["X-Signup-Accepted"] = "1"
    meta = request.app.state.meta
    if not meta.enabled:
        return
    # The page's own address, or else the site's: what the caller says isn't trusted.
    url = (
        body.url
        if body.url in {settings.app_url + "/", settings.app_url + "/#/"}
        else settings.app_url
    )
    background.add_task(
        meta.send,
        "CompleteRegistration",
        signup_event_id(user.id),
        source_url=url,
        user_id=user.id,
        email=user.email,
        phone=user.phone,
        ip=_client_ip(request),
        agent=request.headers.get("user-agent", ""),
        fbp=body.fbp,
        fbc=body.fbc,
    )


class Touch(ContractModel):
    source: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,64}$")
    medium: str = Field(default="", pattern=r"^[a-zA-Z0-9_.-]{0,64}$")
    campaign: str = Field(default="", pattern=r"^[a-zA-Z0-9_.-]{0,64}$")


class AnalyticsConsent(ContractModel):
    granted: bool
    client_id: str = Field(default="", pattern=r"^[a-f0-9-]{36}$")
    first: Touch | None = None
    last: Touch | None = None
    signup: bool = False
    decision_at: int | None = Field(default=None, ge=0, le=9_007_199_254_740_991)
    touch_at: int = Field(default=0, ge=0, le=9_007_199_254_740_991)

    @model_validator(mode="after")
    def require_context(self):
        if self.granted and not (self.client_id and self.first and self.last):
            raise ValueError("analytics consent needs a client ID and campaign context")
        return self


@router.post("/analytics", include_in_schema=False)
def analytics_consent(body: AnalyticsConsent, user: UserDep, store: StoreDep) -> dict:
    result = store.conversions.consent(user.id, body)
    if result is False:
        raise HTTPException(409, "Superseded consent")
    return {"user_id": result}
