"""Give an account credits by hand (testers, goodwill, your own account):

    python -m canvas_api.grant_credits someone@example.com 1000 [--days 365]

Uses DATABASE_URL. The person must have signed in once.
"""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta

from .config import Settings
from .files import UrlSigner, make_files
from .store import Store, now


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("email")
    args.add_argument("credits", type=int)
    args.add_argument("--days", type=int, default=365, help="until they expire")
    options = args.parse_args()
    if options.credits <= 0 or options.days <= 0:
        sys.exit("credits and days must be positive")
    settings = Settings.from_env()
    files = make_files(settings.storage, settings.bucket, settings.data_dir)
    store = Store(settings.database_url, files, UrlSigner(settings.url_secret))
    try:
        user = store.user_by_email(options.email)
        if user is None:
            sys.exit("no account has that email: sign in to the app once first")
        until = now() + timedelta(days=options.days)
        store.grant_credits(user, "admin", options.credits, until)
        print(f"Granted {options.credits} credits; balance {store.balance(user)[0]}")
    finally:
        store.close()


if __name__ == "__main__":
    main()
