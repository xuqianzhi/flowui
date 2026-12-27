"""Credits, free daily use, subscriptions and what Stripe has told us.

Writes run one at a time (the store's lock, one API instance), so a charge
reads the balance and takes from it without another charge in between."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from ..billing import identity, plans
from ..contract import ErrorCode, MediaKind
from ..errors import ApiError
from ..ids import new_id
from .base import Db, _dt, _ts, day_start, now


@dataclass(frozen=True)
class Item:
    """One thing to pay for."""

    kind: MediaKind
    model: str
    credits: int
    # May use the plan's free daily allowance.
    free: bool = False
    # A video's resolution ("": not a video). A plan may not allow it.
    resolution: str = ""


@dataclass(frozen=True)
class Subscription:
    user_id: str
    subscription_id: str
    plan: str
    status: str
    period_end: datetime | None
    cancel_at_period_end: bool

    @property
    def active(self) -> bool:
        return self.status in plans.ACTIVE_STATUSES


# Temporary job_id for a text action in progress or a job awaiting storage.
PENDING = "pending"
# How long refunded credits last when the ones they came from have expired.
REFUND_DAYS = 7


def _next_month() -> datetime:
    first = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return (first + timedelta(days=32)).replace(day=1)


class BillingMixin:
    admin_emails: frozenset[str]  # StoreBase
    new_free_per_day: int  # StoreBase

    # --- admins ------------------------------------------------------------------

    def is_admin_account(self, user_id: str) -> bool:
        if not self.admin_emails:
            return False
        row = self._one("SELECT email FROM users WHERE id = ?", user_id)
        return row is not None and row["email"].lower() in self.admin_emails

    def grant_admin_month(self, user_id: str) -> None:
        """An admin's credits for this calendar month (UTC), given once, the
        first time they're needed. They expire at its end."""
        if not self.is_admin_account(user_id):
            return
        ref = f"admin-month:{user_id}:{datetime.now(UTC):%Y-%m}"
        if self._one("SELECT 1 AS x FROM credit_grants WHERE ref = ?", ref) is None:
            self.grant_credits(
                user_id, "admin", plans.ADMIN_PLAN.credits, _next_month(), ref=ref
            )

    def refill_admin(self, user_id: str) -> None:
        """The same credits again, until the end of the month."""
        self.grant_credits(user_id, "admin", plans.ADMIN_PLAN.credits, _next_month())

    # --- the plan ----------------------------------------------------------------

    def account_plan(self, user_id: str) -> plans.Plan:
        """What someone's account gets and allows: the plan of an active
        subscription; without one, an admin's, or while bought or granted
        credits last, ``CREDITS_ONLY_PLAN``'s models and limits, or the free
        plan. Admins have no limits on models, collections or projects."""
        sub = self.subscription(user_id)
        plan = plans.PLANS.get(sub.plan) if sub and sub.active else None
        admin = self.is_admin_account(user_id)
        if plan is None and admin:
            plan = plans.ADMIN_PLAN
        elif plan is None:
            plan = plans.FREE
            marks = ", ".join("?" for _ in plans.CREDITS_ONLY_SOURCES)
            if self._one(
                "SELECT 1 AS x FROM credit_grants WHERE user_id = ? "
                f"AND source IN ({marks}) AND remaining > 0 AND expires_at > ?",
                user_id,
                *plans.CREDITS_ONLY_SOURCES,
                _ts(now()),
            ):
                plan = replace(
                    plans.CREDITS_ONLY_PLAN, free_text_per_day=0, free_images_per_day=0
                )
        if admin:
            plan = replace(plan, models=None, resolutions=None, collections=None, projects=None)
        return plan

    def grant_free_month(self, user_id: str) -> None:
        """Someone without an active subscription gets the free plan's credits
        each calendar month (UTC), the first time they're needed, until its
        end: once per email and per phone number, so a second account (or a
        deleted one made again) gets nothing more. At most
        ``new_free_per_day`` people start each day."""
        sub = self.subscription(user_id)
        if (sub and sub.active) or self.is_admin_account(user_id):
            return
        row = self._one("SELECT email, phone FROM users WHERE id = ?", user_id)
        who = identity.identities(row["email"], row["phone"]) if row else []
        if not who:
            return
        month = f"{datetime.now(UTC):%Y-%m}"
        marks = ", ".join("?" for _ in who)
        had_sql = f"SELECT identity FROM free_months WHERE month = ? AND identity IN ({marks})"
        # Asked often: nothing to write for most.
        if {r["identity"] for r in self._all(had_sql, month, *who)}.issuperset(who):
            return
        with self._tx() as db:
            had = db.execute(had_sql, (month, *who)).fetchall()
            known = db.execute(
                "SELECT created_at FROM trial_claims "
                f"WHERE identity IN ({marks}) OR user_id = ? ORDER BY created_at",
                (*who, user_id),
            ).fetchall()
            if not known:
                today = db.execute(
                    "SELECT COUNT(DISTINCT user_id) AS n FROM trial_claims "
                    "WHERE created_at >= ?",
                    (_ts(day_start()),),
                ).fetchone()
                if int(today["n"]) >= self.new_free_per_day:
                    return
            for one in who:
                db.execute(
                    "INSERT INTO trial_claims (identity, user_id, created_at) "
                    "VALUES (?, ?, ?) ON CONFLICT (identity) DO NOTHING",
                    (one, user_id, known[0]["created_at"] if known else _ts(now())),
                )
                db.execute(
                    "INSERT INTO free_months (identity, month, user_id) VALUES (?, ?, ?) "
                    "ON CONFLICT (identity, month) DO NOTHING",
                    (one, month, user_id),
                )
            if not had:
                # With the record, so one can't be written without the other.
                self._grant(
                    db,
                    user_id,
                    "free",
                    plans.FREE.credits,
                    _next_month(),
                    ref=f"free:{user_id}:{month}",
                )

    def has_free_month(self, user_id: str) -> bool:
        """Whether this month's free credits are this account's: not for one
        the daily cap or a throwaway address left out."""
        month = f"{datetime.now(UTC):%Y-%m}"
        return (
            self._one(
                "SELECT 1 AS x FROM free_months WHERE user_id = ? AND month = ?", user_id, month
            )
            is not None
        )

    # --- balance and free use ----------------------------------------------------

    @staticmethod
    def _grants(db: Db, user_id: str) -> list[dict]:
        """Grants with credits left, in the order they're spent: free ones
        first, then the soonest to expire. ("trial": granted before the free
        plan.)"""
        return db.execute(
            "SELECT id, source, remaining, expires_at FROM credit_grants "
            "WHERE user_id = ? AND remaining > 0 AND expires_at > ? "
            "ORDER BY source NOT IN ('free', 'trial'), expires_at, created_at",
            (user_id, _ts(now())),
        ).fetchall()

    def balance(self, user_id: str) -> tuple[int, int]:
        """(credits left, of which free ones)."""
        with self._conn() as db:
            grants = self._grants(db, user_id)
        total = sum(g["remaining"] for g in grants)
        return total, sum(g["remaining"] for g in grants if g["source"] in ("free", "trial"))

    @staticmethod
    def _free_used(db: Db, payer: str) -> dict[str, int]:
        rows = db.execute(
            "SELECT kind, COUNT(*) AS n FROM charges WHERE payer_id = ? AND free "
            "AND NOT refunded AND created_at >= ? GROUP BY kind",
            (payer, _ts(day_start())),
        ).fetchall()
        return {r["kind"]: int(r["n"]) for r in rows}

    def free_used_today(self, payer: str) -> dict[str, int]:
        with self._conn() as db:
            return self._free_used(db, payer)

    # --- paying ------------------------------------------------------------------

    def take(
        self, payer: str, actor: str, items: list[Item], plan: plans.Plan | None = None
    ) -> list[str]:
        """Pay for every item, or none (402): free use where the plan (the
        payer's, looked up unless given) allows, else credits. Returns a charge
        ID for each."""
        self.grant_admin_month(payer)
        self.grant_free_month(payer)
        allowance = (plan or self.account_plan(payer)).free_per_day
        charges: list[str] = []
        with self._tx() as db:
            used = self._free_used(db, payer)
            grants = [dict(g) for g in self._grants(db, payer)]
            # Before this batch takes any: what a refusal says there is.
            have = sum(g["remaining"] for g in grants)
            for item in items:
                kind = item.kind.value
                free = item.free and used.get(kind, 0) < allowance.get(kind, 0)
                if free:
                    used[kind] = used.get(kind, 0) + 1
                charge = new_id("chg")
                credits = 0 if free else item.credits
                db.execute(
                    "INSERT INTO charges (id, payer_id, actor_id, kind, model, credits, free, "
                    "job_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        charge,
                        payer,
                        actor,
                        kind,
                        item.model,
                        credits,
                        free,
                        PENDING,
                        _ts(now()),
                    ),
                )
                if self._spend(db, payer, charge, credits, grants):
                    # Raising undoes the whole batch.
                    raise self._not_enough(payer, actor, items, have)
                charges.append(charge)
        return charges

    def _spend(self, db, payer, charge, credits, grants) -> int:
        """Take `credits` from the grants; returns what they couldn't cover."""
        left = credits
        for grant in grants:
            if not left:
                break
            taken = min(left, grant["remaining"])
            if not taken:
                continue
            grant["remaining"] -= taken
            left -= taken
            db.execute(
                "UPDATE credit_grants SET remaining = remaining - ? WHERE id = ?",
                (taken, grant["id"]),
            )
            self._log(db, payer, -taken, "charge", grant["id"], charge)
        return left

    @staticmethod
    def _not_enough(payer: str, actor: str, items: list[Item], have: int) -> ApiError:
        needed = sum(i.credits for i in items)
        whose = "you have" if payer == actor else "this collection's owner has"
        return ApiError(
            402,
            ErrorCode.insufficient_credits,
            f"not enough credits: this needs {needed} and {whose} {have}",
            {"needed": str(needed)},
        )

    @staticmethod
    def _log(db: Db, user, delta: int, reason: str, grant=None, charge=None) -> None:
        db.execute(
            "INSERT INTO credit_ledger (user_id, delta, reason, grant_id, charge_id, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (user, delta, reason, grant, charge, _ts(now())),
        )

    def record_cost(
        self,
        usd: float | None,
        input_tokens: int,
        output_tokens: int,
        *,
        charge_id: str = "",
        job_id: str = "",
    ) -> None:
        """What a charged use cost at the provider (by charge or by job)."""
        column, value = ("id", charge_id) if charge_id else ("job_id", job_id)
        if not value or (usd is None and not input_tokens and not output_tokens):
            return
        with self._tx() as db:
            db.execute(
                "UPDATE charges SET cost_usd = ?, input_tokens = ?, output_tokens = ? "
                f"WHERE {column} = ?",
                (usd, input_tokens, output_tokens, value),
            )

    def settle_charge(self, charge_id: str) -> None:
        """What was paid for was delivered: not to be given back."""
        with self._tx() as db:
            db.execute(
                "UPDATE charges SET job_id = NULL WHERE id = ? AND job_id = ?",
                (charge_id, PENDING),
            )

    def refund_unfinished(self) -> int:
        """At startup: give back every charge whose work will never be
        delivered (cut off by a restart, failed, or canceled before it was
        sent) and wasn't given back then. Returns how many."""
        rows = self._all(
            "SELECT c.id FROM charges c LEFT JOIN jobs j ON j.id = c.job_id "
            "WHERE NOT c.refunded AND (c.job_id = ? OR j.status = 'failed' "
            "OR (j.status = 'canceled' AND j.started_at IS NULL "
            "AND j.provider_task_id IS NULL AND j.provider_seed IS NULL))",
            PENDING,
        )
        return sum(self.refund_charge(r["id"]) for r in rows)

    def refund_charge(self, charge_id: str) -> bool:
        """Give back a charge's credits or free use, once."""
        with self._tx() as db:
            row = db.execute(
                "UPDATE charges SET refunded = TRUE WHERE id = ? AND NOT refunded "
                "RETURNING payer_id",
                (charge_id,),
            ).fetchone()
            if row is None:
                return False
            # It no longer counts against the daily limits either.
            db.execute("DELETE FROM usage WHERE charge_id = ?", (charge_id,))
            taken = db.execute(
                "SELECT grant_id, SUM(delta) AS delta FROM credit_ledger "
                "WHERE charge_id = ? GROUP BY grant_id",
                (charge_id,),
            ).fetchall()
            for line in taken:
                back = -int(line["delta"])
                grant = self._give_back(db, line["grant_id"], back)
                self._log(db, row["payer_id"], back, "refund", grant, charge_id)
        return True

    @staticmethod
    def _give_back(db: Db, grant_id: str, credits: int) -> str:
        """Return credits to the grant they came from; if it has expired
        meanwhile, as new ones that can still be spent. Returns the grant."""
        grant = db.execute(
            "SELECT user_id, source, expires_at, payment_ref FROM credit_grants WHERE id = ?",
            (grant_id,),
        ).fetchone()
        if grant["expires_at"] > _ts(now()):
            db.execute(
                "UPDATE credit_grants SET remaining = remaining + ? WHERE id = ?",
                (credits, grant_id),
            )
            return grant_id
        new = new_id("grt")
        db.execute(
            "INSERT INTO credit_grants (id, user_id, source, amount, remaining, "
            "expires_at, payment_ref, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                new,
                grant["user_id"],
                grant["source"],
                credits,
                credits,
                _ts(now() + timedelta(days=REFUND_DAYS)),
                grant["payment_ref"],
                _ts(now()),
            ),
        )
        return new

    @staticmethod
    def _release_unsent(db: Db, jobs_sql: str, args: tuple) -> list[str]:
        """Before jobs are deleted: unlink the charges of those never sent to
        the model, as "pending" so even a crash can't lose their refund.
        `jobs_sql` selects the jobs' ids. Returns the charges to refund."""
        rows = db.execute(
            "UPDATE charges SET job_id = ? WHERE NOT refunded AND job_id IN ("
            f"{jobs_sql} AND j.status = 'queued' AND j.provider_task_id IS NULL "
            "AND j.provider_seed IS NULL) RETURNING id",
            (PENDING, *args),
        ).fetchall()
        return [r["id"] for r in rows]

    def refund_job(self, job_id: str) -> None:
        row = self._one("SELECT id FROM charges WHERE job_id = ?", job_id)
        if row:
            self.refund_charge(row["id"])

    # --- granting ----------------------------------------------------------------

    def grant_credits(
        self,
        user_id: str,
        source: str,
        amount: int,
        expires_at: datetime,
        ref: str | None = None,
        payment_ref: str | None = None,
    ) -> bool:
        """Add credits. False if `ref` was already granted."""
        with self._tx() as db:
            return self._grant(db, user_id, source, amount, expires_at, ref, payment_ref)

    def _grant(
        self,
        db: Db,
        user_id: str,
        source: str,
        amount: int,
        expires_at: datetime,
        ref: str | None = None,
        payment_ref: str | None = None,
    ) -> bool:
        grant = new_id("grt")
        added = db.execute(
            "INSERT INTO credit_grants (id, user_id, source, amount, remaining, "
            "expires_at, ref, payment_ref, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (ref) DO NOTHING",
            (
                grant,
                user_id,
                source,
                amount,
                amount,
                _ts(expires_at),
                ref,
                payment_ref,
                _ts(now()),
            ),
        ).rowcount
        if added:
            self._log(db, user_id, amount, source, grant)
        return bool(added)

    def plan_credits_granted(self, user_id: str, period_end: datetime) -> int:
        row = self._one(
            "SELECT COALESCE(SUM(amount), 0) AS n FROM credit_grants "
            "WHERE user_id = ? AND source = 'plan' AND expires_at = ?",
            user_id,
            _ts(period_end),
        )
        return int(row["n"])

    def remove_credits(
        self,
        *,
        reason: str,
        user_id: str | None = None,
        source: str | None = None,
        payment_ref: str | None = None,
        share: float = 1,
    ) -> list[str]:
        """Take back unused credits (a refund, dispute or ended plan) until
        `share` of each matching grant's amount has been taken for `reason`:
        a payment refunded in parts counts each part once. Returns whose the
        grants are, even with nothing left to take."""
        where, args = [], []
        for column, value in (
            ("user_id", user_id),
            ("source", source),
            ("payment_ref", payment_ref),
        ):
            if value is not None:
                where.append(f"{column} = ?")
                args.append(value)
        if not args:
            raise ValueError("say whose credits to remove")
        with self._tx() as db:
            rows = db.execute(
                "SELECT id, user_id, amount, remaining FROM credit_grants WHERE "
                + " AND ".join(where),
                args,
            ).fetchall()
            for r in rows:
                before = db.execute(
                    "SELECT COALESCE(SUM(-delta), 0) AS n FROM credit_ledger "
                    "WHERE grant_id = ? AND reason = ?",
                    (r["id"], reason),
                ).fetchone()
                taken = min(r["remaining"], round(r["amount"] * share) - int(before["n"]))
                if taken <= 0:
                    continue
                db.execute(
                    "UPDATE credit_grants SET remaining = remaining - ? WHERE id = ?",
                    (taken, r["id"]),
                )
                self._log(db, r["user_id"], -taken, reason, r["id"])
        return sorted({r["user_id"] for r in rows})

    def credit_lines(self, user_id: str) -> list[dict]:
        """The newest changes to the balance."""
        return self._all(
            "SELECT l.delta, l.reason, l.created_at, c.model FROM credit_ledger l "
            "LEFT JOIN charges c ON c.id = l.charge_id WHERE l.user_id = ? "
            "ORDER BY l.seq DESC LIMIT 50",
            user_id,
        )

    # --- Stripe --------------------------------------------------------------------

    def customer_id(self, user_id: str) -> str | None:
        row = self._one(
            "SELECT stripe_customer_id FROM billing_customers WHERE user_id = ?", user_id
        )
        return row["stripe_customer_id"] if row else None

    def customer_user(self, customer_id: str) -> str | None:
        row = self._one(
            "SELECT user_id FROM billing_customers WHERE stripe_customer_id = ?", customer_id
        )
        return row["user_id"] if row else None

    def save_customer(self, user_id: str, customer_id: str) -> None:
        with self._tx() as db:
            db.execute(
                "INSERT INTO billing_customers (user_id, stripe_customer_id) VALUES (?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET "
                "stripe_customer_id = excluded.stripe_customer_id",
                (user_id, customer_id),
            )

    def flag_customer(self, user_id: str) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE billing_customers SET flagged = TRUE WHERE user_id = ?", (user_id,)
            )

    def user_exists(self, user_id: str) -> bool:
        return self._one("SELECT 1 AS x FROM users WHERE id = ?", user_id) is not None

    def subscription(self, user_id: str) -> Subscription | None:
        r = self._one("SELECT * FROM subscriptions WHERE user_id = ?", user_id)
        if r is None:
            return None
        return Subscription(
            r["user_id"],
            r["stripe_subscription_id"],
            r["plan"],
            r["status"],
            _dt(r["period_end"]),
            bool(r["cancel_at_period_end"]),
        )

    def save_subscription(self, sub: Subscription) -> None:
        """Keep the user's one subscription. An ended one never replaces a
        different, live one (Stripe's events can arrive late)."""
        current = self.subscription(sub.user_id)
        if (
            current
            and current.subscription_id != sub.subscription_id
            and current.active
            and not sub.active
        ):
            return
        with self._tx() as db:
            db.execute(
                "INSERT INTO subscriptions (user_id, stripe_subscription_id, plan, status, "
                "period_end, cancel_at_period_end, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET "
                "stripe_subscription_id = excluded.stripe_subscription_id, "
                "plan = excluded.plan, status = excluded.status, "
                "period_end = excluded.period_end, "
                "cancel_at_period_end = excluded.cancel_at_period_end, "
                "updated_at = excluded.updated_at",
                (
                    sub.user_id,
                    sub.subscription_id,
                    sub.plan,
                    sub.status,
                    _ts(sub.period_end),
                    sub.cancel_at_period_end,
                    _ts(now()),
                ),
            )

    def event_seen(self, event_id: str) -> bool:
        return self._one("SELECT 1 AS x FROM stripe_events WHERE id = ?", event_id) is not None

    def record_event(self, event_id: str, receipt=None) -> bool:
        with self._tx() as db:
            new = db.execute(
                "INSERT INTO stripe_events (id, created_at) VALUES (?, ?) "
                "ON CONFLICT (id) DO NOTHING RETURNING id",
                (event_id, _ts(now())),
            ).fetchone()
            if new and receipt:
                self.conversions.stage(db, receipt)
            return bool(new)
