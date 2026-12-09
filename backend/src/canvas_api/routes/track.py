"""What the browser tells the server about ads (frontend/src/adTracking.ts):
that the person accepted or declined the ad cookies, and that they just
signed up, for Meta's Conversions API (see ads.py). Never in the API contract:
only our own pages call it."""

from __future__ import annotations

import json
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import Field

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
    store.set_ad_consent(user.id, body.granted, body.fbp, body.fbc, _source(body))


@router.post("/signup", status_code=204, include_in_schema=False)
def signup(
    body: AdContext,
    request: Request,
    background: BackgroundTasks,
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
    meta = request.app.state.meta
    if not meta.enabled:
        return
    # The page's own address, or else the site's: what the caller says isn't trusted.
    ours = body.url == settings.app_url or body.url.startswith(settings.app_url + "/")
    url = body.url if ours else settings.app_url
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
