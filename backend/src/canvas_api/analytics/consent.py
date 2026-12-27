"""Version account choices separately from provider identifiers and attribution."""

import time


def accept_choice(db, user: str, provider: str, grant: bool, decision_at: int | None) -> bool:
    # Serialize across processes, including the first decision and deletion of a profile.
    account = db.execute(
        "SELECT ad_consent FROM users WHERE id=? FOR UPDATE", (user,)
    ).fetchone()
    previous = db.execute(
        "SELECT granted, decided_at FROM tracking_choices WHERE user_id=? AND provider=?",
        (user, provider),
    ).fetchone()
    if decision_at == 0:
        # A passive refresh may update context only while a grant is still active.
        if previous:
            return previous["granted"] == grant
        if provider == "ads":
            return account["ad_consent"] == grant
        profile = db.execute(
            "SELECT 1 FROM analytics_profiles WHERE user_id=?", (user,)
        ).fetchone()
        return bool(profile) == grant

    # Older clients lack a timestamp. Never let an old automatic grant undo withdrawal.
    if decision_at is None and grant:
        return not previous or previous["granted"]
    stamp = decision_at or time.time_ns() // 1_000_000
    if previous and (
        stamp < previous["decided_at"] or (stamp == previous["decided_at"] and grant)
    ):
        return previous["granted"] == grant
    db.execute(
        """INSERT INTO tracking_choices (user_id, provider, decided_at, granted)
           VALUES (?,?,?,?) ON CONFLICT (user_id,provider) DO UPDATE
           SET decided_at=excluded.decided_at, granted=excluded.granted""",
        (user, provider, stamp, grant),
    )
    return True
