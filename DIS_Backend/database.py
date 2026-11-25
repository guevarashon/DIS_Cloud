import os

import psycopg
from dotenv import load_dotenv

# Load configuration from the backend's private .env file.
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BACKEND_DIR, ".env"))


def get_connection():
    """Connect to the existing Neon PostgreSQL database."""
    database_url = os.getenv("DATABASE_URL", "").strip()

    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not configured on the backend server."
        )

    return psycopg.connect(
        database_url,
        connect_timeout=10,
        sslmode="require"
    )