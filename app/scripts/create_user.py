import argparse

from app.database import SessionLocal
from app.models import User


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an API user")
    parser.add_argument("name", help="Display name")
    parser.add_argument("--id", type=int, help="Optional explicit numeric user ID")
    arguments = parser.parse_args()

    with SessionLocal() as db:
        if arguments.id is not None and db.get(User, arguments.id) is not None:
            raise SystemExit(f"User {arguments.id} already exists")
        user = User(name=arguments.name)
        if arguments.id is not None:
            user.id = arguments.id
        db.add(user)
        db.commit()
        db.refresh(user)
        print(f"Created user id={user.id} name={user.name!r}")


if __name__ == "__main__":
    main()
