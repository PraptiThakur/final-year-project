import getpass
import traceback

from sqlalchemy import select, text, inspect
from app.core.database import Base, get_db
from app.models.auth import User, UserSession
from app.schemas.auth import RegisterRequest
from app.services.authentication import hash_password, verify_password


def main():
    print("\n=== MARINEGUARD AUTHENTICATION REPAIR ===")

    generator = get_db()
    db = next(generator)

    try:
        print("\n[1/4] Checking database connection...")

        db.execute(text("SELECT 1"))
        bind = db.get_bind()

        print("Database connection: SUCCESS")
        print("Database type:", bind.dialect.name)

        print("\n[2/4] Initializing authentication tables...")

        Base.metadata.create_all(
            bind=bind,
            tables=[
                User.__table__,
                UserSession.__table__,
            ],
            checkfirst=True,
        )

        tables = inspect(bind).get_table_names()

        print("Users table:", "users" in tables)
        print("Sessions table:", "user_sessions" in tables)

        print("\n[3/4] Configure your officer account")

        email = input("Officer email: ").strip().lower()

        existing = db.scalar(
            select(User).where(User.email == email)
        )

        if existing:
            print("Account already exists.")
            print("Role:", existing.role)
            print("Active:", existing.is_active)

            password = getpass.getpass(
                "Existing MarineGuard password: "
            )

            if verify_password(password, existing.password_hash):
                print("Password verification: SUCCESS")
            else:
                print("Incorrect password. Account unchanged.")
                return

            if existing.role != "officer" or not existing.is_active:
                print("Account is not an active officer.")
                return

        else:
            name = input("Officer full name: ").strip()

            password = getpass.getpass(
                "Create a new MarineGuard password: "
            )

            confirmation = getpass.getpass(
                "Confirm password: "
            )

            if password != confirmation:
                print("Passwords do not match.")
                return

            if len(password) < 12:
                print("Use at least 12 characters.")
                return

            data = RegisterRequest(
                full_name=name,
                email=email,
                password=password,
            )

            user = User(
                full_name=data.full_name.strip(),
                email=str(data.email).lower(),
                password_hash=hash_password(data.password),
                role="officer",
                is_active=True,
            )

            db.add(user)
            db.commit()

            print("Officer account created successfully.")

        print("\n[4/4] Authentication database ready")
        print("=== AUTHENTICATION REPAIR SUCCESSFUL ===")

    except Exception as exc:
        db.rollback()

        print("\n=== REPAIR FAILED ===")
        print("Error type:", type(exc).__name__)

        message = str(exc).lower()

        if "connection refused" in message:
            print("CAUSE: Database server is not running or unreachable.")
        elif "password authentication failed" in message:
            print("CAUSE: Incorrect database credentials.")
        elif "does not exist" in message:
            print("CAUSE: A required database or object may be missing.")
        else:
            print("Inspect the failing code location below.")

        traceback.print_tb(exc.__traceback__)

    finally:
        db.close()
        generator.close()


if __name__ == "__main__":
    main()
