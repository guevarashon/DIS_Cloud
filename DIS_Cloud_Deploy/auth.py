import hashlib
import secrets

from database import get_connection


def verify_password(password: str, salt: str, stored_hash: str) -> bool:
    """Verify a password using the existing DIS hashing method."""
    try:
        calculated_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt),
            300000
        ).hex()

        return secrets.compare_digest(calculated_hash, stored_hash)

    except (ValueError, TypeError):
        return False


def get_user_context(conn, username: str):
    """Retrieve the current account role and permissions."""
    user = conn.execute(
        """
        SELECT username, COALESCE(role, 'User')
        FROM users
        WHERE username = %s
        """,
        (username,)
    ).fetchone()

    if not user:
        return None

    stored_username, role = user

    permission_rows = conn.execute(
        """
        SELECT permission_key
        FROM user_permissions
        WHERE username = %s AND allowed = 1
        """,
        (stored_username,)
    ).fetchall()

    return {
        "username": stored_username,
        "role": role,
        "permissions": [row[0] for row in permission_rows]
    }


def authenticate_user(username: str, password: str):
    """Verify an existing DIS account and retrieve its permissions."""
    with get_connection() as conn:
        user = conn.execute(
            """
            SELECT username, salt, password_hash
            FROM users
            WHERE username = %s
            """,
            (username,)
        ).fetchone()

        if not user:
            return None

        stored_username, salt, stored_hash = user

        if not verify_password(password, salt, stored_hash):
            return None

        return get_user_context(conn, stored_username)


def get_current_user(username: str):
    """Retrieve the current account and permissions from the database."""
    with get_connection() as conn:
        return get_user_context(conn, username)