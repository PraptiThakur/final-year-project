from sqlalchemy import text
from app.core.database import engine

with engine.connect() as connection:
    result = connection.execute(
        text("SELECT current_database(), current_user")
    )
    print("Database connection successful:", result.fetchone())
