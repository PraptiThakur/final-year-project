from sqlalchemy import select
from app.core.database import SessionLocal
from app.models.auth import User
from app.services.authentication import verify_password

with SessionLocal() as db:
    user = db.scalar(
        select(User).where(
            User.email == "testofficer@example.com"
        )
    )

    if user is None:
        print("ERROR: User not found")
    else:
        result = verify_password(
            "MarineGuardTest2026!",
            user.password_hash
        )
        print("User found:", user.email)
        print("Password matches:", result)
        print("Account active:", user.is_active)
