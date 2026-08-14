"""Bootstrap/issue an API token directly against the database, bypassing the
API's own admin-gated /auth/tokens endpoint. Use this once, to create the
first admin account; afterwards that admin can issue further tokens via the
API.

Usage:
    python scripts/issue_token.py --name "Filip Kohutek" --email filip@example.com --role admin
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.auth.security import generate_plaintext_token, hash_token  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.domain.models import ApiToken, User, UserRole  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", choices=[r.value for r in UserRole], default=UserRole.CLINICIAN.value)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.email).first()
        if user is None:
            user = User(name=args.name, email=args.email, role=UserRole(args.role))
            db.add(user)
            db.flush()

        plaintext = generate_plaintext_token()
        db.add(ApiToken(user_id=user.id, token_hash=hash_token(plaintext)))
        db.commit()

        print(f"Issued token for {args.email} (role={args.role}, user_id={user.id}):")
        print(plaintext)
        print("\nStore this securely — it will not be shown again.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
