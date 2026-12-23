"""Grant or revoke officer access from the server console."""
import argparse

from .database import connect, initialize


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    initialize()
    with connect() as db:
        result = db.execute("UPDATE members SET admin=? WHERE email=? AND active=1",
                            (not args.revoke, args.email.strip().lower()))
        if not result.rowcount:
            parser.error("No active member with that email.")
        db.execute("DELETE FROM sessions WHERE member IN (SELECT id FROM members WHERE email=?)",
                   (args.email.strip().lower(),))
    print("Role updated. Sign in again.")


if __name__ == "__main__":
    main()
