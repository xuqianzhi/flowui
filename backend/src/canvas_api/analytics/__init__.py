"""Consent-gated conversion events. Delivery never runs inside a business transaction."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from .consent import accept_choice
from .google import Google
from .payments import Receipt, key, payment_record

if TYPE_CHECKING:
    from ..store import Store

log = logging.getLogger(__name__)


@contextmanager
def isolated():
    try:
        yield
    except Exception:
        # Exception messages can contain identifiers or a provider URL.
        log.warning("Conversion reporting unavailable")


class _Batch:
    """One locked profile and campaign snapshot for a group of related events."""

    def __init__(self, db, user: str, milestones=(), snapshot=None):
        self.db = db
        self.user = user
        self.profile = (
            snapshot
            or db.execute(
                "SELECT * FROM analytics_profiles WHERE user_id=? FOR UPDATE", (user,)
            ).fetchone()
        )
        self.known = set()
        if self.profile and milestones:
            rows = db.execute(
                "SELECT event_key FROM analytics_events WHERE user_id=? AND event_key=ANY(?)",
                (user, list(milestones)),
            ).fetchall()
            self.known = {r["event_key"] for r in rows}
        self.campaign = None

    def add(self, name: str, event_key: str = "", *, requires_sale=None, **params):
        event_key = event_key or name
        if not self.profile or event_key in self.known:
            return
        if self.campaign is None:
            self.campaign = {}
            for prefix in ("first", "last"):
                touch = json.loads(self.profile[prefix + "_touch"])
                self.campaign.update({prefix + "_" + k: v for k, v in touch.items() if v})
        params.update(self.campaign)
        params["event_id"] = key(self.profile["public_id"] + ":" + event_key)
        body = {
            "client_id": self.profile["client_id"],
            "user_id": self.profile["public_id"],
            "timestamp_micros": self.profile.get("timestamp_micros")
            or int(datetime.now(UTC).timestamp() * 1_000_000),
            "consent": {"ad_user_data": "DENIED", "ad_personalization": "DENIED"},
            "events": [{"name": name, "params": params}],
        }
        self.db.execute(
            """INSERT INTO analytics_events
               (user_id,event_key,name,payload,retry_at,requires_sale)
               VALUES (?,?,?,?,clock_timestamp(),?) ON CONFLICT DO NOTHING""",
            (self.user, event_key, name, json.dumps(body), requires_sale),
        )


class Conversions:
    def __init__(self, store: Store):
        self.store = store
        self.provider: Google | None = None

    def consent(self, user: str, data) -> str | bool | None:
        with self.store._tx() as db:
            if not accept_choice(db, user, "analytics", data.granted, data.decision_at):
                return False
            if not data.granted:
                db.execute("DELETE FROM analytics_profiles WHERE user_id = ?", (user,))
                return None
            if not self.provider:
                return None
            row = db.execute(
                """INSERT INTO analytics_profiles AS profile
                   (user_id, public_id, client_id, first_touch, last_touch, last_touch_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (user_id) DO UPDATE SET client_id = excluded.client_id,
                   last_touch = CASE WHEN excluded.last_touch_at > profile.last_touch_at
                                     THEN excluded.last_touch ELSE profile.last_touch END,
                   last_touch_at = GREATEST(profile.last_touch_at, excluded.last_touch_at)
                   RETURNING *""",
                (
                    user,
                    uuid4().hex,
                    data.client_id,
                    data.first.model_dump_json(),
                    data.last.model_dump_json(),
                    data.touch_at if data.last.source != "direct" else 0,
                ),
            ).fetchone()
            if (
                data.signup
                and db.execute(
                    "SELECT 1 FROM users WHERE id=? "
                    "AND created_at::timestamptz > now()-interval '1 day'",
                    (user,),
                ).fetchone()
            ):
                _Batch(db, user, snapshot=row).add("sign_up")
            return row["public_id"]

    def project(self, user: str):
        if self.provider:
            with isolated(), self.store._tx() as db:
                _Batch(db, user, ("first_project_created",)).add("first_project_created")

    def generated(self, kind: str, *, job_id: str = "", user: str = ""):
        if self.provider:
            with isolated(), self.store._tx() as db:
                if job_id:
                    actor = db.execute(
                        "SELECT actor_id FROM charges WHERE job_id = ?", (job_id,)
                    ).fetchone()
                    if not actor or not actor["actor_id"]:
                        return
                    user = actor["actor_id"]
                batch = _Batch(db, user, ("first_generation", "first_video_completed"))
                batch.add("first_generation", media_kind=kind)
                if kind == "video":
                    batch.add("first_video_completed")

    def checkout(self, user: str, session: dict, item: str):
        if self.provider and session.get("livemode") and session.get("id"):
            with isolated(), self.store._tx() as db:
                _Batch(db, user).add(
                    "begin_checkout", "checkout:" + key(session["id"]), plan=item
                )

    def receipt(self, event, purchase, stripe):
        if self.provider:
            with isolated():
                return payment_record(self.store, event, purchase, stripe)
        return None

    @staticmethod
    def stage(db, receipt: Receipt):
        # The webhook marker and its consent-scoped receipt commit together.
        profile = db.execute(
            """SELECT public_id,client_id,first_touch,last_touch FROM analytics_profiles
               WHERE user_id=? FOR UPDATE""",
            (receipt.user,),
        ).fetchone()
        if profile:
            profile["timestamp_micros"] = int(datetime.now(UTC).timestamp() * 1_000_000)
            db.execute(
                "INSERT INTO analytics_receipts(user_id,data) VALUES (?,?)",
                (receipt.user, json.dumps([asdict(receipt), profile])),
            )

    def process_receipt(self):
        # A failed expansion rolls back only this transaction. The dispatcher can retry it.
        row = None
        try:
            with self.store._tx() as db:
                row = db.execute(
                    """SELECT id,data,created_at<now()-interval '70 hours' AS expired
                       FROM analytics_receipts WHERE retry_at<=now()
                       ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"""
                ).fetchone()
                if not row:
                    return
                if not row["expired"]:
                    data, profile = json.loads(row["data"])
                    self._expand(db, Receipt(**data), profile)
                db.execute("DELETE FROM analytics_receipts WHERE id=?", (row["id"],))
        except Exception:
            log.warning("Payment reporting deferred")
            if row:
                with isolated(), self.store._tx() as db:
                    db.execute(
                        "UPDATE analytics_receipts SET retry_at=now()+interval '1 minute' "
                        "WHERE id=?",
                        (row["id"],),
                    )

    def _expand(self, db, receipt, profile):
        user, ref = receipt.user, receipt.reference
        batch = _Batch(
            db, user, ("first_paid_subscription",) if receipt.kind == "sale" else (), profile
        )
        if receipt.kind == "cancel":
            batch.add("subscription_cancelled", "ended:" + ref)
            return
        if receipt.kind == "sale":
            value = receipt.cents / 100
            batch.add(
                "purchase",
                "sale:" + ref,
                transaction_id=ref,
                value=value,
                currency=receipt.currency,
                payment_type=receipt.category,
                plan=receipt.plan,
                items=[{"item_id": receipt.plan, "price": value, "quantity": 1}],
            )
            if receipt.category != "topup":
                batch.add("first_paid_subscription", plan=receipt.plan)
        else:
            db.execute(
                """INSERT INTO analytics_refunds (user_id,transaction_id,total_cents)
                   VALUES (?,?,?) ON CONFLICT (user_id,transaction_id) DO UPDATE
                   SET total_cents=GREATEST(analytics_refunds.total_cents,
                                            excluded.total_cents)""",
                (user, ref, receipt.cents),
            )
        row = db.execute(
            """SELECT total_cents, reported_cents FROM analytics_refunds
               WHERE user_id=? AND transaction_id=? AND total_cents>reported_cents
               AND EXISTS (SELECT 1 FROM analytics_events WHERE user_id=? AND event_key=?)
               FOR UPDATE""",
            (user, ref, user, "sale:" + ref),
        ).fetchone()
        if row:
            batch.add(
                "refund",
                f"refund:{ref}:{row['total_cents']}",
                requires_sale="sale:" + ref,
                transaction_id=ref,
                currency=receipt.currency,
                value=(row["total_cents"] - row["reported_cents"]) / 100,
            )
            db.execute(
                "UPDATE analytics_refunds SET reported_cents=total_cents "
                "WHERE user_id=? AND transaction_id=?",
                (user, ref),
            )

    def deliver_one(self) -> bool:
        if not self.provider:
            return False
        self.process_receipt()
        # Lease one event. Don't hold a connection or lock across the network request.
        with self.store._tx() as db:
            db.execute(
                "UPDATE analytics_events SET retry_at=NULL, payload='', outcome='expired' "
                "WHERE retry_at<=now() AND (attempts>=8 OR "
                "created_at<=now()-interval '70 hours')"
            )
            row = db.execute(
                """UPDATE analytics_events SET attempts=attempts+1,
                       retry_at=now()+interval '1 minute' * (attempts+1)
                   WHERE (user_id,event_key) = (SELECT user_id,event_key FROM analytics_events
                       WHERE retry_at<=now() AND attempts<8
                       AND (requires_sale IS NULL OR EXISTS (
                           SELECT 1 FROM analytics_events AS sale
                           WHERE sale.user_id=analytics_events.user_id
                             AND sale.event_key=analytics_events.requires_sale
                             AND sale.outcome='sent'))
                       AND created_at>now()-interval '70 hours'
                       ORDER BY retry_at FOR UPDATE SKIP LOCKED LIMIT 1)
                   RETURNING user_id,event_key,payload"""
            ).fetchone()
        if not row:
            return False
        body = json.loads(row["payload"])
        # Consent withdrawal deletes the profile and all pending deliveries.
        if not self.store._one(
            "SELECT 1 FROM analytics_profiles WHERE public_id=?", body["user_id"]
        ):
            return True
        if self.provider.send(body):
            with self.store._tx() as db:
                db.execute(
                    "UPDATE analytics_events SET retry_at=NULL, payload='', outcome='sent' "
                    "WHERE user_id=? AND event_key=? AND payload=?",
                    (row["user_id"], row["event_key"], row["payload"]),
                )
        return True

    async def dispatch(self):
        while True:
            with isolated():
                if await asyncio.to_thread(self.deliver_one):
                    continue
            await asyncio.sleep(10)
