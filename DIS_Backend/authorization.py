
from fastapi import Depends, HTTPException, status

from auth import get_current_user
from security import get_current_username


def get_authenticated_user(
    username: str = Depends(get_current_username)
):
    """Verify the token and reload the current account from Neon."""
    try:
        user = get_current_user(username)

        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Account no longer exists."
            )

        return user

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account verification service is unavailable."
        )


def require_permission(permission_key: str):
    """Require a permission, allowing Administrators to bypass it."""

    def permission_checker(
        user: dict = Depends(get_authenticated_user)
    ):
        if user["role"] == "Administrator":
            return user

        if permission_key not in user["permissions"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action."
            )

        return user

    return permission_checker


def require_administrator(
    user: dict = Depends(get_authenticated_user)
):
    """Restrict an operation to Administrator accounts."""

    if user["role"] != "Administrator":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required."
        )

    return user
