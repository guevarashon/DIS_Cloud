from datetime import date
import hashlib
import math
import secrets
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from auth import authenticate_user, get_current_user
from database import get_connection
from security import create_access_token, get_current_username
from authorization import require_permission, require_administrator

app = FastAPI(
    title="DIS Backend API",
    version="1.0.0"
)

MOBILE_DIR = Path(__file__).resolve().parent / "mobile"

app.mount(
    "/mobile",
    StaticFiles(directory=str(MOBILE_DIR), html=True),
    name="mobile",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8080",
        "http://localhost:8080",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def validate_existing_database_schema():
    """Read-only validation of the existing DIS PostgreSQL schema."""
    required_columns = {
        "users": {"username", "salt", "password_hash", "role"},
        "parts": {
            "id", "code", "name", "category", "unit", "stock",
            "reorder_level", "cost", "markup_mode", "markup_percent",
            "pricing_mode", "selling_price", "is_active"
        },
        "orders": {
            "id", "po", "part_id", "supplier", "qty_ordered",
            "qty_received", "order_date", "expected_date", "status",
            "supplier_code", "supplier_address", "supplier_phone",
            "confirmed", "sent", "unit_cost", "order_type", "customer_id", "customer_code", "customer_name"
        },
        "receipts": {"id", "order_id", "qty", "received_date", "unit_cost"},
        "stock_movements": {
            "id", "part_id", "movement_type", "quantity",
            "reference", "notes", "movement_date"
        },
        "suppliers": {"id", "supplier_code", "supplier_name", "address", "phone_number"},
        "customers": {
            "id", "customer_code", "customer_name", "address",
            "contact_number", "email", "notes"
        },
        "customer_orders": {
            "id", "customer_code", "customer_name", "customer_address",
            "contact_number", "part_id", "quantity", "unit_price",
            "total", "order_date", "status"
        },
        "app_settings": {"setting_key", "setting_value"},
        "sales": {
            "id", "customer_name", "customer_code", "customer_address",
            "contact_number", "part_id", "quantity", "unit_price",
            "total", "release_date", "sale_group", "unit_cost_at_sale",
            "payment_type", "notes"
        },
        "user_permissions": {"username", "permission_key", "allowed"},
    }

    with get_connection() as conn:
        rows = conn.execute(
            "SELECT table_name, column_name "
            "FROM information_schema.columns "
            "WHERE table_schema = current_schema()"
        ).fetchall()

    actual = {}
    for table_name, column_name in rows:
        actual.setdefault(table_name, set()).add(column_name)

    problems = []
    for table_name, expected in required_columns.items():
        if table_name not in actual:
            problems.append(f"Missing table: {table_name}")
            continue
        missing = sorted(expected - actual[table_name])
        if missing:
            problems.append(
                f"{table_name}: missing columns: {', '.join(missing)}"
            )

    if problems:
        details = "\n".join(problems)
        raise RuntimeError(
            "The existing PostgreSQL database does not match the DIS schema. "
            "No database changes were made.\n" + details
        )


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class SettingsUpdateRequest(BaseModel):
    settings: dict[str, str]


class AdminCreateAccountRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=10, max_length=256)


class AdminPasswordResetRequest(BaseModel):
    password: str = Field(min_length=10, max_length=256)


class AdminRoleUpdateRequest(BaseModel):
    role: str = Field(pattern='^(Administrator|User)$')


class AdminPermissionsUpdateRequest(BaseModel):
    permissions: dict[str, bool]


class InventoryPartRequest(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(default="", max_length=100)
    unit: str = Field(min_length=1, max_length=50)
    stock: int = Field(default=0, ge=0)
    reorder_level: int = Field(default=0, ge=0)
    markup_mode: str = Field(default="global", pattern="^(global|individual)$")
    markup_percent: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    pricing_mode: str = Field(default="markup", pattern="^(markup|manual)$")
    selling_price: float = Field(default=0, ge=0, allow_inf_nan=False)


class InventoryPartUpdateRequest(InventoryPartRequest):
    pass


class SupplierRequest(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    address: str = Field(default="", max_length=500)
    phone: str = Field(default="", max_length=50)


class SupplierUpdateRequest(SupplierRequest):
    pass


class AddOrderRequest(BaseModel):
    po: str = Field(min_length=1, max_length=100)
    part_id: int = Field(gt=0)
    supplier: str = Field(min_length=1, max_length=200)
    qty_ordered: int = Field(gt=0)
    unit_cost: float = Field(ge=0, allow_inf_nan=False)
    order_date: date | None = None
    expected_date: date | None = None
    order_type: str = Field(default="Replenishment", pattern="^(Replenishment|Customer Order)$")
    customer_id: int | None = Field(default=None, gt=0)


class ReceiveLine(BaseModel):
    order_id: int = Field(gt=0)
    qty: int = Field(gt=0)


class ReceiveRequest(BaseModel):
    po: str = Field(min_length=1, max_length=100)
    items: list[ReceiveLine] = Field(min_length=1)


class SaleLine(BaseModel):
    part: str = Field(min_length=1, max_length=200)
    qty: int = Field(gt=0)


class SaleRequest(BaseModel):
    customer: str = Field(min_length=1, max_length=200)
    code: str = Field(default="", max_length=100)
    payment_type: str = Field(default="Cash", pattern="^(Cash|Credit)$")
    notes: str = Field(default="", max_length=1000)
    items: list[SaleLine] = Field(min_length=1)

class SaleUpdateRequest(BaseModel):
    customer: str = Field(min_length=1, max_length=200)
    code: str = Field(default="", max_length=100)
    release_date: date
    payment_type: str = Field(default="Cash", pattern="^(Cash|Credit)$")
    notes: str = Field(default="", max_length=1000)
    items: list[SaleLine] = Field(min_length=1)

class CustomerOrderRequest(BaseModel):
    customer_code: str = Field(min_length=1, max_length=100)
    part: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0)

@app.get("/dashboard/summary")
def get_dashboard_summary(
    user: dict = Depends(require_permission("inventory"))
):
    try:
        with get_connection() as conn:
            parts = conn.execute(
                "SELECT COUNT(*) FROM parts"
            ).fetchone()[0]

            open_orders = conn.execute(
                "SELECT COUNT(*) FROM orders WHERE qty_received < qty_ordered"
            ).fetchone()[0]

            low_stock = conn.execute(
                "SELECT COUNT(*) FROM parts WHERE stock <= reorder_level"
            ).fetchone()[0]

            received_today = conn.execute(
"SELECT COALESCE(SUM(qty), 0) FROM receipts WHERE received_date = CURRENT_DATE::text"
            ).fetchone()[0]

        return {
            "total_parts": parts,
            "open_orders": open_orders,
            "low_stock": low_stock,
            "received_today": received_today
        }

    except Exception as exc:
        print(f"Dashboard summary error: {type(exc).__name__}: {exc}", flush=True)
        raise HTTPException(
            status_code=503,
            detail="Dashboard summary service is unavailable."
        )


@app.get("/health")
def health_check():
    return {
        "status": "online",
        "application": "DIS Backend API"
    }


@app.post("/auth/login")
def login(request: LoginRequest):
    try:
        user = authenticate_user(
            request.username,
            request.password
        )



        if not user:
            raise HTTPException(
                status_code=401,
                detail="Incorrect username or password."
            )
        token = create_access_token(user["username"])

        return {
            "access_token": token,
            "token_type": "bearer",
            "username": user["username"],
            "role": user["role"],
            "permissions": user["permissions"]
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Authentication service is temporarily unavailable."
        )


@app.get("/auth/me")
def get_my_account(
    username: str = Depends(get_current_username)
):
    try:
        user = get_current_user(username)

        if not user:
            raise HTTPException(
                status_code=401,
                detail="Account no longer exists."
            )

        return {
            "authenticated": True,
            "username": user["username"],
            "role": user["role"],
            "permissions": user["permissions"]
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Account verification service is unavailable."
        )



@app.get("/settings")
def get_settings(username: str = Depends(get_current_username)):
    try:
        user = get_current_user(username)
        if not user:
            raise HTTPException(status_code=401, detail="Account no longer exists.")

        keys = (
            "company_name", "company_address", "company_phone",
            "company_details", "inventory_categories",
            "global_markup_percent", "vat_percent"
        )
        placeholders = ", ".join(["%s"] * len(keys))
        with get_connection() as conn:
            rows = conn.execute(
                f"SELECT setting_key, setting_value FROM app_settings WHERE setting_key IN ({placeholders})",
                keys
            ).fetchall()
            settings = dict(rows)
            if user.get("role") == "Administrator":
                row = conn.execute(
                    "SELECT setting_value FROM app_settings WHERE setting_key = %s",
                    ("protected_admin_username",)
                ).fetchone()
                if row:
                    settings["protected_admin_username"] = row[0]

        return {"settings": settings}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Could not retrieve application settings.")


@app.put("/settings")
def update_settings(
    request: SettingsUpdateRequest,
    user: dict = Depends(require_permission("settings"))
):
    allowed_limits = {
        "company_name": 200,
        "company_address": 500,
        "company_phone": 100,
        "company_details": 1000,
        "inventory_categories": 5000,
        "global_markup_percent": 50,
        "vat_percent": 50
    }
    try:
        if not request.settings:
            raise HTTPException(status_code=400, detail="No settings were provided.")
        unknown = set(request.settings) - set(allowed_limits)
        if unknown:
            raise HTTPException(status_code=400, detail="One or more settings are not allowed to be changed.")

        clean = {}
        for key, raw_value in request.settings.items():
            value = raw_value.strip()
            if len(value) > allowed_limits[key]:
                raise HTTPException(status_code=400, detail=f"{key} is too long.")
            if key in ("global_markup_percent", "vat_percent"):
                try:
                    number = float(value or "0")
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"{key} must be a valid number.")
                if not math.isfinite(number) or number < 0:
                    raise HTTPException(status_code=400, detail=f"{key} must be a valid non-negative number.")
                if key == "vat_percent" and number > 100:
                    raise HTTPException(status_code=400, detail="VAT percentage must be between 0 and 100.")
            if key == "inventory_categories":
                categories = list(dict.fromkeys(line.strip() for line in value.splitlines() if line.strip()))
                if not categories:
                    raise HTTPException(status_code=400, detail="Enter at least one inventory category.")
                value = "\n".join(categories)
            clean[key] = value

        with get_connection() as conn:
            for key, value in clean.items():
                conn.execute(
                    "INSERT INTO app_settings(setting_key, setting_value) VALUES(%s, %s) "
                    "ON CONFLICT(setting_key) DO UPDATE SET setting_value = EXCLUDED.setting_value",
                    (key, value)
                )
        return {"saved": True, "settings": clean}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Could not save application settings.")


# ---------------------------------------------------------
# ADMINISTRATOR ACCOUNT MANAGEMENT
# Administrator-only account and permission operations
# ---------------------------------------------------------

ADMIN_PERMISSION_KEYS = (
    "inventory", "orders", "unsend_purchase_orders", "receiving",
    "manage_receipts", "sales", "customer_orders", "customers",
    "add_customers", "edit_customers", "delete_customers", "suppliers",
    "history", "reports", "settings", "edit_inventory",
    "delete_inventory", "delete_posted_sales"
)


def _get_protected_admin_username(conn):
    row = conn.execute(
        "SELECT setting_value FROM app_settings WHERE setting_key = %s",
        ("protected_admin_username",)
    ).fetchone()
    return row[0] if row and row[0] else ""


@app.get("/admin/accounts")
def admin_list_accounts(admin: dict = Depends(require_administrator)):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT username, COALESCE(role, 'User') FROM users ORDER BY LOWER(username)"
            ).fetchall()
        return {
            "accounts": [
                {"username": row[0], "role": row[1]}
                for row in rows
            ]
        }
    except Exception:
        raise HTTPException(status_code=503, detail="Could not retrieve accounts.")


@app.post("/admin/accounts")
def admin_create_account(
    request: AdminCreateAccountRequest,
    admin: dict = Depends(require_administrator)
):
    username = request.username.strip()
    if len(username) < 3:
        raise HTTPException(status_code=400, detail="Username must have at least 3 characters.")

    salt = secrets.token_hex(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", request.password.encode("utf-8"), bytes.fromhex(salt), 300000
    ).hex()

    try:
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO users (username, salt, password_hash, role) "
                "VALUES (%s, %s, %s, 'Administrator')",
                (username, salt, password_hash)
            )
            for permission_key in ADMIN_PERMISSION_KEYS:
                conn.execute(
                    "INSERT INTO user_permissions(username, permission_key, allowed) "
                    "VALUES(%s, %s, 1) "
                    "ON CONFLICT(username, permission_key) "
                    "DO UPDATE SET allowed = EXCLUDED.allowed",
                    (username, permission_key)
                )
        return {"created": True, "username": username, "role": "Administrator"}
    except Exception as exc:
        if exc.__class__.__name__ == "UniqueViolation":
            raise HTTPException(status_code=409, detail="Username already exists.")
        raise HTTPException(status_code=503, detail="Could not create the account.")


@app.put("/admin/accounts/{username}/password")
def admin_reset_account_password(
    username: str,
    request: AdminPasswordResetRequest,
    admin: dict = Depends(require_administrator)
):
    username = username.strip()
    salt = secrets.token_hex(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", request.password.encode("utf-8"), bytes.fromhex(salt), 300000
    ).hex()
    try:
        with get_connection() as conn:
            result = conn.execute(
                "UPDATE users SET salt = %s, password_hash = %s WHERE username = %s",
                (salt, password_hash, username)
            )
            if result.rowcount == 0:
                raise HTTPException(status_code=404, detail="Account not found.")
        return {"updated": True, "username": username}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Could not reset the account password.")


@app.put("/admin/accounts/{username}/role")
def admin_change_account_role(
    username: str,
    request: AdminRoleUpdateRequest,
    admin: dict = Depends(require_administrator)
):
    username = username.strip()
    new_role = request.role
    try:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT username, COALESCE(role, 'User') FROM users "
                "ORDER BY username FOR UPDATE"
            ).fetchall()
            target = next((row for row in rows if row[0] == username), None)
            if not target:
                raise HTTPException(status_code=404, detail="Account not found.")

            old_role = target[1]
            if old_role == new_role:
                return {"updated": True, "username": username, "role": new_role, "changed": False}

            protected_owner = _get_protected_admin_username(conn)
            if new_role != "Administrator" and username == protected_owner:
                raise HTTPException(status_code=403, detail="The protected owner account cannot be downgraded.")
            if new_role != "Administrator" and username == admin["username"]:
                raise HTTPException(status_code=403, detail="You cannot revoke Administrator access from your own account.")

            if old_role == "Administrator" and new_role != "Administrator":
                admin_count = sum(1 for row in rows if row[1] == "Administrator")
                if admin_count <= 1:
                    raise HTTPException(status_code=403, detail="The last Administrator account cannot be downgraded.")

            conn.execute(
                "UPDATE users SET role = %s WHERE username = %s",
                (new_role, username)
            )
        return {"updated": True, "username": username, "role": new_role, "changed": True}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Could not update the account role.")


@app.get("/admin/accounts/{username}/permissions")
def admin_get_account_permissions(
    username: str,
    admin: dict = Depends(require_administrator)
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT COALESCE(role, 'User') FROM users WHERE username = %s",
                (username,)
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Account not found.")
            permission_rows = conn.execute(
                "SELECT permission_key FROM user_permissions "
                "WHERE username = %s AND allowed = 1",
                (username,)
            ).fetchall()
        return {
            "username": username,
            "role": row[0],
            "permissions": {key: any(item[0] == key for item in permission_rows)
                            for key in ADMIN_PERMISSION_KEYS}
        }
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Could not retrieve account permissions.")


@app.put("/admin/accounts/{username}/permissions")
def admin_update_account_permissions(
    username: str,
    request: AdminPermissionsUpdateRequest,
    admin: dict = Depends(require_administrator)
):
    username = username.strip()
    supplied = request.permissions
    unknown = set(supplied) - set(ADMIN_PERMISSION_KEYS)
    if unknown:
        raise HTTPException(status_code=400, detail="One or more permission keys are not recognized.")
    if set(supplied) != set(ADMIN_PERMISSION_KEYS):
        raise HTTPException(status_code=400, detail="All 18 permission settings must be provided.")

    try:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT COALESCE(role, 'User') FROM users WHERE username = %s FOR UPDATE",
                (username,)
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Account not found.")
            if row[0] == "Administrator":
                raise HTTPException(
                    status_code=409,
                    detail="Administrator accounts have full access. Change the account role to User first."
                )

            for permission_key in ADMIN_PERMISSION_KEYS:
                conn.execute(
                    "INSERT INTO user_permissions(username, permission_key, allowed) "
                    "VALUES(%s, %s, %s) "
                    "ON CONFLICT(username, permission_key) "
                    "DO UPDATE SET allowed = EXCLUDED.allowed",
                    (username, permission_key, int(supplied[permission_key]))
                )
        return {"saved": True, "username": username, "permissions": supplied}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Could not save account permissions.")


@app.delete("/admin/accounts/{username}")
def admin_delete_account(
    username: str,
    admin: dict = Depends(require_administrator)
):
    username = username.strip()
    if username == admin["username"]:
        raise HTTPException(status_code=403, detail="You cannot delete the account currently signed in.")

    try:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT username, COALESCE(role, 'User') FROM users "
                "ORDER BY username FOR UPDATE"
            ).fetchall()
            target = next((row for row in rows if row[0] == username), None)
            if not target:
                raise HTTPException(status_code=404, detail="Account not found.")

            protected_owner = _get_protected_admin_username(conn)
            if username == protected_owner:
                raise HTTPException(status_code=403, detail="The protected owner account cannot be deleted.")

            if target[1] == "Administrator":
                admin_count = sum(1 for row in rows if row[1] == "Administrator")
                if admin_count <= 1:
                    raise HTTPException(status_code=403, detail="The last Administrator account cannot be deleted.")

            conn.execute("DELETE FROM user_permissions WHERE username = %s", (username,))
            conn.execute("DELETE FROM users WHERE username = %s", (username,))
            conn.execute(
                "UPDATE stock_movements SET notes = REPLACE(notes, %s, '[deleted account]') "
                "WHERE POSITION(%s IN notes) > 0",
                (username, username)
            )
            conn.execute(
                "UPDATE stock_movements SET username = %s WHERE username = %s",
                ("[deleted account]", username)
            )
        return {"deleted": True, "username": username}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Could not delete the account.")


# ---------------------------------------------------------
# INVENTORY SETTINGS - GET CATEGORIES
# Requires: inventory permission
# ---------------------------------------------------------

@app.get("/settings/inventory-categories")
def get_inventory_categories(
    user: dict = Depends(require_permission("inventory"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT setting_value
                FROM app_settings
                WHERE setting_key = %s
                """,
                ("inventory_categories",)
            ).fetchone()

        return {
            "categories": (
                row[0] if row and row[0]
                else "Automotive parts\nMaintenance parts\nEquipment parts"
            )
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve inventory categories."
        )

# INVENTORY - CREATE
# Requires: inventory permission
# ---------------------------------------------------------

@app.post("/inventory")
def add_inventory_part(
    request: InventoryPartRequest,
    user: dict = Depends(require_permission("inventory"))
):
    code = request.code.strip()
    name = request.name.strip()
    unit = request.unit.strip()

    if not code or not name or not unit:
        raise HTTPException(
            status_code=400,
            detail="Part code, part name, and unit are required."
        )

    if (
        request.markup_mode == "individual"
        and request.pricing_mode == "markup"
        and request.markup_percent is None
    ):
        raise HTTPException(
            status_code=400,
            detail="Individual markup percentage is required."
        )

    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                INSERT INTO parts
                (
                    code, name, category, unit, stock,
                    reorder_level, cost, markup_mode,
                    markup_percent, pricing_mode, selling_price
                )
                VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    code,
                    name,
                    request.category.strip(),
                    unit,
                    request.stock,
                    request.reorder_level,
                    request.markup_mode,
                    request.markup_percent,
                    request.pricing_mode,
                    request.selling_price if request.pricing_mode == "manual" else 0
                )
            ).fetchone()

        return {
            "message": "Inventory part added successfully.",
            "id": row[0]
        }

    except Exception as err:
        from psycopg.errors import UniqueViolation

        if isinstance(err, UniqueViolation):
            raise HTTPException(
                status_code=409,
                detail="That part code already exists."
            )

        raise HTTPException(
            status_code=503,
            detail="Could not add the inventory part."
        )
# ---------------------------------------------------------
# INVENTORY - UPDATE
# Requires: edit_inventory permission
# ---------------------------------------------------------

@app.put("/inventory/{part_id}")
def update_inventory_part(
    part_id: int,
    request: InventoryPartUpdateRequest,
    user: dict = Depends(require_permission("edit_inventory"))
):
    code = request.code.strip()
    name = request.name.strip()
    unit = request.unit.strip()

    if not code or not name or not unit:
        raise HTTPException(
            status_code=400,
            detail="Part code, part name, and unit are required."
        )

    if (
        request.markup_mode == "individual"
        and request.pricing_mode == "markup"
        and request.markup_percent is None
    ):
        raise HTTPException(
            status_code=400,
            detail="Individual markup percentage is required."
        )

    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                UPDATE parts
                SET
                    code = %s,
                    name = %s,
                    category = %s,
                    unit = %s,
                    stock = %s,
                    reorder_level = %s,
                    markup_mode = %s,
                    markup_percent = %s,
                    pricing_mode = %s,
                    selling_price = %s
                WHERE id = %s
                  AND COALESCE(is_active, 1) = 1
                RETURNING id
                """,
                (
                    code,
                    name,
                    request.category.strip(),
                    unit,
                    request.stock,
                    request.reorder_level,
                    request.markup_mode,
                    request.markup_percent,
                    request.pricing_mode,
                    request.selling_price if request.pricing_mode == "manual" else 0,
                    part_id
                )
            ).fetchone()

        if not row:
            raise HTTPException(
                status_code=404,
                detail="Active inventory part was not found."
            )

        return {
            "message": "Inventory part updated successfully.",
            "id": row[0]
        }

    except HTTPException:
        raise

    except Exception as err:
        from psycopg.errors import UniqueViolation

        if isinstance(err, UniqueViolation):
            raise HTTPException(
                status_code=409,
                detail="That part code is already being used."
            )

        raise HTTPException(
            status_code=503,
            detail="Could not update the inventory part."
        )
# ---------------------------------------------------------
# INVENTORY - ARCHIVE
# Requires: delete_inventory permission
# ---------------------------------------------------------

@app.delete("/inventory/{part_id}")
def archive_inventory_part(
    part_id: int,
    user: dict = Depends(require_permission("delete_inventory"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                UPDATE parts
                SET is_active = 0
                WHERE id = %s
                  AND COALESCE(is_active, 1) = 1
                RETURNING id
                """,
                (part_id,)
            ).fetchone()

        if not row:
            raise HTTPException(
                status_code=404,
                detail="Active inventory part was not found."
            )

        return {
            "message": "Inventory part archived successfully.",
            "id": row[0]
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not archive the inventory part."
        )
# INVENTORY - READ ONLY
# Requires: inventory permission
# ---------------------------------------------------------

@app.get("/inventory")
def list_inventory(
    search: str = "",
    user: dict = Depends(require_permission("inventory"))
):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    id,
                    code,
                    name,
                    COALESCE(category, ''),
                    COALESCE(unit, ''),
                    COALESCE(stock, 0),
                    COALESCE(cost, 0),
                    COALESCE(markup_mode, 'global'),
                    markup_percent,
                    COALESCE(pricing_mode, 'markup'),
                    COALESCE(selling_price, 0),
                    COALESCE(is_active, 1)
                FROM parts
                WHERE COALESCE(is_active, 1) = 1
                  AND (
                      %s = ''
                      OR CAST(id AS TEXT) ILIKE %s
                      OR code ILIKE %s
                      OR name ILIKE %s
                  )
                ORDER BY name
                """,
                (
                    search.strip(),
                    f"%{search.strip()}%",
                    f"%{search.strip()}%",
                    f"%{search.strip()}%"
                )
            ).fetchall()

            setting_row = conn.execute(
                """
                SELECT setting_value
                FROM app_settings
                WHERE setting_key = %s
                """,
                ("global_markup_percent",)
            ).fetchone()

        global_markup = float(
            (setting_row[0] if setting_row else "0") or 0
        )

        inventory = []

        for row in rows:
            (
                part_id, code, name, category, unit, stock, cost,
                markup_mode, item_markup, pricing_mode,
                manual_price, is_active
            ) = row

            if str(pricing_mode or "markup").lower() == "manual":
                selling_price = float(manual_price or 0)
            else:
                if (
                    str(markup_mode or "global").lower() == "individual"
                    and item_markup is not None
                ):
                    markup = float(item_markup)
                else:
                    markup = global_markup

                selling_price = round(
                    float(cost or 0) * (1 + markup / 100.0),
                    2
                )

            inventory.append({
                "id": part_id,
                "code": code,
                "name": name,
                "category": category,
                "unit": unit,
                "stock": stock,
                "cost": float(cost or 0),
                "selling_price": selling_price,
                "markup_mode": markup_mode,
                "markup_percent": item_markup,
                "pricing_mode": pricing_mode,
                "is_active": is_active
            })

        return {"inventory": inventory}

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Inventory service is unavailable."
        )
# ---------------------------------------------------------
# INVENTORY - GET SINGLE PART
# Requires: inventory permission
# ---------------------------------------------------------

@app.get("/inventory/{part_id}")
def get_inventory_part(
    part_id: int,
    user: dict = Depends(require_permission("inventory"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT
                    id,
                    code,
                    name,
                    COALESCE(unit, ''),
                    COALESCE(stock, 0),
                    COALESCE(reorder_level, 0),
                    COALESCE(category, ''),
                    COALESCE(markup_mode, 'global'),
                    markup_percent,
                    COALESCE(pricing_mode, 'markup'),
                    COALESCE(selling_price, 0)
                FROM parts
                WHERE id = %s
                  AND COALESCE(is_active, 1) = 1
                """,
                (part_id,)
            ).fetchone()

        if not row:
            raise HTTPException(
                status_code=404,
                detail="Active inventory part was not found."
            )

        return {
            "part": {
                "id": row[0],
                "code": row[1],
                "name": row[2],
                "unit": row[3],
                "stock": row[4],
                "reorder_level": row[5],
                "category": row[6],
                "markup_mode": row[7],
                "markup_percent": row[8],
                "pricing_mode": row[9],
                "selling_price": float(row[10] or 0)
            }
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve the inventory part."
        )
# PURCHASE ORDERS - READ ONLY
# Requires: orders permission
# ---------------------------------------------------------

@app.get("/orders")
def list_orders(
    user: dict = Depends(require_permission("orders"))
):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    o.po,
                    COALESCE(MAX(o.supplier), ''),
                    COUNT(*),
                    SUM(o.qty_ordered),
                    SUM(o.qty_received),
                    SUM(o.qty_ordered - o.qty_received),
                    MIN(o.order_date),
                    MAX(o.expected_date),
                    CASE
                        WHEN MIN(o.confirmed) = 0
                            THEN 'Unconfirmed Draft'
                        WHEN MAX(o.sent) = 0
                            THEN 'Confirmed - Not Sent'
                        WHEN SUM(o.qty_received) = 0
                            THEN 'Sent / Pending'
                        WHEN SUM(o.qty_received) < SUM(o.qty_ordered)
                            THEN 'Partial'
                        ELSE 'Complete'
                    END
                FROM orders o
                GROUP BY o.po
                ORDER BY MAX(o.id) DESC
                """
            ).fetchall()

        return {
            "orders": [
                {
                    "po": row[0],
                    "supplier": row[1],
                    "item_lines": row[2],
                    "qty_ordered": row[3],
                    "qty_received": row[4],
                    "qty_remaining": row[5],
                    "order_date": row[6],
                    "expected_date": row[7],
                    "status": row[8]
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Purchase Orders service is unavailable."
        )


@app.get("/orders/customers")
def get_order_customers(
    user: dict = Depends(require_permission("orders"))
):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, customer_code, customer_name
                FROM customers
                ORDER BY customer_name
                """
            ).fetchall()

        return {
            "customers": [
                {
                    "id": row[0],
                    "customer_code": row[1] or "",
                    "customer_name": row[2] or ""
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to load customers for Purchase Orders."
        )


@app.get("/orders/{po}")
def get_order_details(
    po: str,
    user: dict = Depends(require_permission("orders"))
):
    try:
        with get_connection() as conn:
            header = conn.execute(
                """
SELECT
    MAX(supplier),
    MAX(supplier_code),
    MAX(supplier_address),
    MAX(supplier_phone),
    MIN(order_date),
    MAX(expected_date),
    MIN(confirmed),
    MAX(sent),
    COUNT(*),
    MAX(COALESCE(order_type, 'Replenishment')),
    MAX(customer_id),
    MAX(customer_code),
    MAX(customer_name)
                FROM orders
                WHERE po = %s
                """,
                (po,)
            ).fetchone()

            if not header or not header[8]:
                raise HTTPException(
                    status_code=404,
                    detail="Purchase Order not found."
                )

            rows = conn.execute(
                """
                SELECT
                    o.id,
                    o.part_id,
                    p.code,
                    p.name,
                    o.qty_ordered,
                    o.qty_received,
                    o.qty_ordered - o.qty_received,
                    COALESCE(o.unit_cost, 0),
                    o.supplier,
                    CASE
                        WHEN o.confirmed = 0 THEN 'Unconfirmed'
                        WHEN o.qty_received = 0 THEN 'Confirmed / Pending'
                        WHEN o.qty_received < o.qty_ordered THEN 'Partial'
                        ELSE 'Complete'
                    END
                FROM orders o
                JOIN parts p ON p.id = o.part_id
                WHERE o.po = %s
                ORDER BY o.id
                """,
                (po,)
            ).fetchall()

        return {
            "po": po,
            "supplier": header[0],
            "supplier_code": header[1],
            "supplier_address": header[2],
            "supplier_phone": header[3],
            "order_date": header[4],
            "expected_date": header[5],
            "confirmed": bool(header[6]),
            "sent": bool(header[7]),
            "order_type": header[9] or "Replenishment",
            "customer_id": header[10],
            "customer_code": header[11] or "",
            "customer_name": header[12] or "",
            "item_lines": [
                {
                    "order_id": row[0],
                    "part_id": row[1],
                    "part_code": row[2],
                    "part_name": row[3],
                    "qty_ordered": row[4],
                    "qty_received": row[5],
                    "qty_remaining": row[6],
                    "unit_cost": row[7],
                    "supplier": row[8],
                    "status": row[9]
                }
                for row in rows
            ]
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Purchase Order details service is unavailable."
        )




@app.post("/orders/{po}/unsend")
def unsend_purchase_order(
    po: str,
    user: dict = Depends(require_permission("unsend_purchase_orders"))
):
    """Unsend a sent P.O. without changing its item or supplier snapshots."""
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*), COALESCE(MAX(sent), 0),
                       COALESCE(SUM(qty_received), 0)
                FROM orders
                WHERE po = %s
                """,
                (po,)
            ).fetchone()

            if not row or row[0] == 0:
                raise HTTPException(
                    status_code=404,
                    detail="Purchase Order not found."
                )

            if not row[1]:
                raise HTTPException(
                    status_code=400,
                    detail="This Purchase Order has not been sent."
                )

            if row[2] > 0:
                raise HTTPException(
                    status_code=409,
                    detail="This Purchase Order has received items and cannot be unsent."
                )

            conn.execute(
                "UPDATE orders SET sent = 0 WHERE po = %s",
                (po,)
            )

        return {
            "po": po,
            "sent": False,
            "message": f"Purchase Order {po} has been unsent."
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not unsend Purchase Order."
        )
@app.delete("/orders/{po}")
def delete_draft_purchase_order(
    po: str,
    user: dict = Depends(require_permission("unsend_purchase_orders"))
):
    """Delete only an unconfirmed draft P.O. with no received items."""
    try:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*), COALESCE(MIN(confirmed), 0), COALESCE(MAX(sent), 0), COALESCE(SUM(qty_received), 0) FROM orders WHERE po = %s",
                (po,)
            ).fetchone()
            if not row or row[0] == 0:
                raise HTTPException(status_code=404, detail="Purchase Order not found.")
            if row[1] or row[2] or row[3] > 0:
                raise HTTPException(status_code=409, detail="Only an unconfirmed P.O. with no received items can be deleted.")
            conn.execute("DELETE FROM orders WHERE po = %s AND confirmed = 0 AND sent = 0", (po,))
        return {"po": po, "deleted": True, "message": f"Draft Purchase Order {po} was deleted. Its number can now be used again."}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Could not delete Purchase Order.")


# ---------------------------------------------------------
# RECEIVING - READ ONLY
# Requires: receiving permission
# ---------------------------------------------------------

@app.get("/receiving")
def list_receiving(
    user: dict = Depends(require_permission("receiving"))
):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    o.po,
                    COALESCE(MAX(o.supplier), ''),
                    COUNT(*),
                    SUM(o.qty_ordered),
                    SUM(o.qty_received),
                    SUM(o.qty_ordered - o.qty_received),
                    MIN(o.order_date),
                    (
                        SELECT MAX(r.received_date)
                        FROM receipts r
                        JOIN orders ox ON ox.id = r.order_id
                        WHERE ox.po = o.po
                    ),
                    CASE
                        WHEN SUM(o.qty_received) = 0 THEN 'Pending'
                        WHEN SUM(o.qty_received) < SUM(o.qty_ordered)
                            THEN 'Partial'
                        ELSE 'Complete'
                    END
                FROM orders o
                WHERE o.confirmed = 1
                  AND o.sent = 1
                GROUP BY o.po
                ORDER BY MAX(o.id) DESC
                """
            ).fetchall()

        return {
            "receiving_orders": [
                {
                    "po": row[0],
                    "supplier": row[1],
                    "item_lines": row[2],
                    "qty_ordered": row[3],
                    "qty_received": row[4],
                    "qty_remaining": row[5],
                    "order_date": row[6],
                    "received_date": row[7],
                    "status": row[8]
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Receiving service is unavailable."
        )


@app.get("/receiving/{po}")
def get_receiving_details(
    po: str,
    user: dict = Depends(require_permission("receiving"))
):
    try:
        with get_connection() as conn:
            header = conn.execute(
                """
                SELECT
                    MAX(supplier),
                    MIN(order_date),
                    MAX(expected_date),
                    MIN(confirmed),
                    MAX(sent),
                    COUNT(*)
                FROM orders
                WHERE po = %s
                """,
                (po,)
            ).fetchone()

            if not header or not header[5]:
                raise HTTPException(
                    status_code=404,
                    detail="Purchase Order not found."
                )

            if not header[3] or not header[4]:
                raise HTTPException(
                    status_code=409,
                    detail="Only confirmed and sent Purchase Orders can be received."
                )

            rows = conn.execute(
                """
                SELECT
                    o.id,
                    p.code,
                    p.name,
                    o.qty_ordered,
                    o.qty_received,
                    o.qty_ordered - o.qty_received,
                    COALESCE(o.unit_cost, 0)
                FROM orders o
                JOIN parts p ON p.id = o.part_id
                WHERE o.po = %s
                ORDER BY o.id
                """,
                (po,)
            ).fetchall()

        return {
            "po": po,
            "supplier": header[0],
            "order_date": header[1],
            "expected_date": header[2],
            "confirmed": bool(header[3]),
            "sent": bool(header[4]),
            "item_lines": [
                {
                    "order_id": row[0],
                    "part_code": row[1],
                    "part_name": row[2],
                    "qty_ordered": row[3],
                    "qty_received": row[4],
                    "qty_remaining": row[5],
                    "unit_cost": row[6]
                }
                for row in rows
            ]
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Receiving details service is unavailable."
        )


@app.get("/receiving/{po}/history")
def get_receipt_history(
    po: str,
    user: dict = Depends(require_permission("receiving"))
):
    try:
        with get_connection() as conn:
            exists = conn.execute(
                "SELECT 1 FROM orders WHERE po = %s LIMIT 1",
                (po,)
            ).fetchone()

            if not exists:
                raise HTTPException(
                    status_code=404,
                    detail="Purchase Order not found."
                )

            rows = conn.execute(
                """
                SELECT
                    r.id,
                    r.received_date,
                    p.code,
                    p.name,
                    r.qty,
                    r.unit_cost,
                    o.id
                FROM receipts r
                JOIN orders o ON o.id = r.order_id
                JOIN parts p ON p.id = o.part_id
                WHERE o.po = %s
                ORDER BY r.id DESC
                """,
                (po,)
            ).fetchall()

        return {
            "po": po,
            "receipts": [
                {
                    "receipt_id": row[0],
                    "received_date": row[1],
                    "part_code": row[2],
                    "part_name": row[3],
                    "qty": row[4],
                    "unit_cost": row[5],
                    "order_id": row[6]
                }
                for row in rows
            ]
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Receipt history service is unavailable."
        )


@app.post("/receiving")
def record_receiving(
    request: ReceiveRequest,
    user: dict = Depends(require_permission("receiving"))
):
    po = request.po.strip()

    if not po:
        raise HTTPException(
            status_code=400,
            detail="P.O. number is required."
        )

    order_ids = [item.order_id for item in request.items]

    if len(order_ids) != len(set(order_ids)):
        raise HTTPException(
            status_code=400,
            detail="An order item can only appear once in a receiving request."
        )

    received_date = date.today().isoformat()
    total_units = 0
    receipt_results = []

    try:
        with get_connection() as conn:
            # Lock every requested order and its part row.
            # Sorting IDs gives concurrent requests a consistent lock order.
            locked_orders = {}

            for order_id in sorted(order_ids):
                row = conn.execute(
                    """
                    SELECT
                        o.id,
                        o.po,
                        o.part_id,
                        o.qty_ordered,
                        o.qty_received,
                        o.unit_cost,
                        o.confirmed,
                        o.sent,
                        p.stock
                    FROM orders o
                    JOIN parts p ON p.id = o.part_id
                    WHERE o.id = %s
                    FOR UPDATE OF o, p
                    """,
                    (order_id,)
                ).fetchone()

                if not row:
                    raise HTTPException(
                        status_code=404,
                        detail=f"P.O. item {order_id} was not found."
                    )

                locked_orders[order_id] = row

            # Validate all lines before inserting any receipt.
            for item in request.items:
                row = locked_orders[item.order_id]

                (
                    order_id,
                    row_po,
                    part_id,
                    qty_ordered,
                    qty_received,
                    unit_cost,
                    confirmed,
                    sent,
                    stock
                ) = row

                if row_po != po or not confirmed or not sent:
                    raise HTTPException(
                        status_code=409,
                        detail="All items must belong to the same confirmed and sent P.O."
                    )

                remaining = qty_ordered - qty_received

                if remaining <= 0:
                    raise HTTPException(
                        status_code=409,
                        detail=f"P.O. item {order_id} has already been fully received."
                    )

                if item.qty > remaining:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Quantity for item {order_id} exceeds its "
                            f"remaining balance of {remaining}."
                        )
                    )

            # Apply all validated receipt changes in this transaction.
            for item in request.items:
                row = locked_orders[item.order_id]

                (
                    order_id,
                    row_po,
                    part_id,
                    qty_ordered,
                    qty_received,
                    unit_cost,
                    confirmed,
                    sent,
                    stock
                ) = row

                receipt_cost = unit_cost or 0

                result = conn.execute(
                    """
                    INSERT INTO receipts (
                        order_id,
                        qty,
                        received_date,
                        unit_cost
                    )
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        order_id,
                        item.qty,
                        received_date,
                        receipt_cost
                    )
                )

                receipt_id = result.fetchone()[0]

                conn.execute(
                    """
                    UPDATE orders
                    SET qty_received = qty_received + %s
                    WHERE id = %s
                    """,
                    (item.qty, order_id)
                )

                conn.execute(
                    """
                    UPDATE parts
                    SET stock = stock + %s, cost = %s
                    WHERE id = %s
                    """,
                    (item.qty, receipt_cost, part_id)
                )

                conn.execute(
                    """
                    INSERT INTO stock_movements (
                        part_id,
                        movement_type,
                        quantity,
                        reference,
                        notes,
                        movement_date,
                        username
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        part_id,
                        "STOCK IN",
                        item.qty,
                        f"PO {po}",
                        "Purchase order receiving",
                        received_date,
                        user.get("username", "")
                    )
                )

                total_units += item.qty

                receipt_results.append({
                    "receipt_id": receipt_id,
                    "order_id": order_id,
                    "qty": item.qty,
                    "unit_cost": receipt_cost
                })

        return {
            "message": "Receiving recorded successfully.",
            "po": po,
            "received_date": received_date,
            "item_lines": len(receipt_results),
            "total_units": total_units,
            "receipts": receipt_results
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to record P.O. receiving."
        )

# ---------------------------------------------------------
# SALES - RECORD SALE
# Requires: sales permission
# ---------------------------------------------------------

@app.post("/sales")
def add_sale(
    request: SaleRequest,
    user: dict = Depends(require_permission("sales"))
):
    customer_name_input = request.customer.strip()
    customer_code_input = request.code.strip()
    payment_type = request.payment_type.strip()
    notes = request.notes.strip()

    if not customer_name_input:
        raise HTTPException(status_code=400, detail="Customer name is required.")

    if not request.items:
        raise HTTPException(status_code=400, detail="Add at least one part to this sale.")

    try:
        with get_connection() as conn:

            customer_row = conn.execute(
                """
                SELECT customer_code, customer_name, address, contact_number
                FROM customers
                WHERE LOWER(customer_code) = LOWER(%s)
                   OR LOWER(customer_name) = LOWER(%s)
                LIMIT 1
                """,
                (customer_code_input, customer_name_input)
            ).fetchone()

            if not customer_row:
                raise HTTPException(
                    status_code=400,
                    detail="Customer not found in Customer Management. Add/register the customer first."
                )

            customer_code, customer_name, customer_address, contact_number = customer_row

            prepared = []
            quantities = {}

            for number, item in enumerate(request.items, start=1):
                part_value = item.part.strip()

                if not part_value:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Select a part for item {number}."
                    )

                part_row = conn.execute(
                    """
                    SELECT id
                    FROM parts
                    WHERE LOWER(code) = LOWER(%s)
                       OR LOWER(name) = LOWER(%s)
                    ORDER BY CASE
                        WHEN LOWER(code) = LOWER(%s) THEN 0
                        ELSE 1
                    END
                    LIMIT 1
                    """,
                    (part_value, part_value, part_value)
                ).fetchone()

                if not part_row:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Part for item {number} was not found. Search by its exact code or name."
                    )

                part_id = part_row[0]
                qty = item.qty

                quantities[part_id] = quantities.get(part_id, 0) + qty
                prepared.append({
                    "part_id": part_id,
                    "qty": qty,
                    "number": number
                })

            locked_parts = {}

            for part_id in sorted(quantities):
                part = conn.execute(
                    """
                    SELECT
                        id,
                        code,
                        name,
                        stock,
                        cost,
                        COALESCE(markup_mode, 'global'),
                        markup_percent,
                        COALESCE(pricing_mode, 'markup'),
                        COALESCE(selling_price, 0)
                    FROM parts
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (part_id,)
                ).fetchone()

                if not part:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Part ID {part_id} no longer exists."
                    )

                locked_parts[part_id] = part

            settings_row = conn.execute(
                """
                SELECT setting_value
                FROM app_settings
                WHERE setting_key = 'global_markup_percent'
                """
            ).fetchone()

            global_markup = float(
                (settings_row[0] if settings_row else "0") or 0
            )

            for part_id, total_qty in quantities.items():
                part = locked_parts[part_id]
                available = int(part[3] or 0)

                if total_qty > available:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Insufficient stock for {part[1]}. "
                            f"Available: {available}; requested: {total_qty}."
                        )
                    )

            today = date.today().isoformat()
            first_sale_id = None
            grand_total = 0.0

            for item in prepared:
                part = locked_parts[item["part_id"]]
                part_id = part[0]
                part_code = part[1]
                qty = item["qty"]

                cost = float(part[4] or 0)
                markup_mode = str(part[5] or "global").lower()
                item_markup = part[6]
                pricing_mode = str(part[7] or "markup").lower()
                manual_price = float(part[8] or 0)

                if pricing_mode == "manual":
                    selling_price = manual_price
                else:
                    if markup_mode == "individual" and item_markup is not None:
                        markup = float(item_markup)
                    else:
                        markup = global_markup

                    selling_price = round(
                        cost * (1 + markup / 100.0),
                        2
                    )

                if selling_price < 0:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Selling price for {part_code} cannot be negative."
                    )

                line_total = qty * selling_price
                sale_group = first_sale_id if first_sale_id is not None else 0

                line_id = conn.execute(
                    """
                    INSERT INTO sales (
                        customer_name,
                        customer_code,
                        customer_address,
                        contact_number,
                        part_id,
                        quantity,
                        unit_price,
                        total,
                        release_date,
                        sale_group,
                        unit_cost_at_sale,
                        payment_type,
                        notes
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s
                    )
                    RETURNING id
                    """,
                    (
                        customer_name,
                        customer_code,
                        customer_address,
                        contact_number,
                        part_id,
                        qty,
                        selling_price,
                        line_total,
                        today,
                        sale_group,
                        cost,
                        payment_type,
                        notes
                    )
                ).fetchone()[0]

                if first_sale_id is None:
                    first_sale_id = line_id

                    conn.execute(
                        "UPDATE sales SET sale_group = %s WHERE id = %s",
                        (first_sale_id, first_sale_id)
                    )

                conn.execute(
                    """
                    INSERT INTO stock_movements (
                        part_id,
                        movement_type,
                        quantity,
                        reference,
                        notes,
                        movement_date,
                        username
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        part_id,
                        "STOCK OUT",
                        qty,
                        f"SALE {line_id}",
                        f"Released to {customer_name} (Sale #{first_sale_id})",
                        today,
                        user.get("username", "")
                    )
                )

                grand_total += line_total

            for part_id, total_qty in quantities.items():
                conn.execute(
                    "UPDATE parts SET stock = stock - %s WHERE id = %s",
                    (total_qty, part_id)
                )

        return {
            "success": True,
            "sale_id": first_sale_id,
            "item_count": len(prepared),
            "grand_total": round(grand_total, 2),
            "message": f"{len(prepared)} item(s) released successfully under Sale #{first_sale_id}."
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to record sale. Please contact the administrator."
        )


# ---------------------------------------------------------
# SALES - EDIT AND DELETE RELEASED SALES
# Requires: delete_posted_sales permission (Administrator bypass)
# ---------------------------------------------------------

@app.put("/sales/{sale_id}")
def update_released_sale(
    sale_id: int,
    request: SaleUpdateRequest,
    user: dict = Depends(require_permission("delete_posted_sales"))
):
    customer_name_input = request.customer.strip()
    customer_code_input = request.code.strip()
    payment_type = request.payment_type.strip()
    notes = request.notes.strip()
    try:
        with get_connection() as conn:
            customer_row = conn.execute(
                """
                SELECT customer_code, customer_name, address, contact_number
                FROM customers
                WHERE LOWER(customer_code) = LOWER(%s)
                   OR LOWER(customer_name) = LOWER(%s)
                LIMIT 1
                """,
                (customer_code_input, customer_name_input)
            ).fetchone()
            if not customer_row:
                raise HTTPException(status_code=400, detail="Customer not found in Customer Management.")
            customer_code, customer_name, customer_address, contact_number = customer_row

            group_row = conn.execute(
                "SELECT COALESCE(NULLIF(sale_group, 0), id) FROM sales WHERE id=%s FOR UPDATE",
                (sale_id,)
            ).fetchone()
            if not group_row:
                raise HTTPException(status_code=404, detail="Released sale was not found.")
            group_id = group_row[0]
            old_rows = conn.execute(
                """
                SELECT id, part_id, quantity, unit_price, unit_cost_at_sale
                FROM sales
                WHERE COALESCE(NULLIF(sale_group, 0), id)=%s
                ORDER BY id
                FOR UPDATE
                """,
                (group_id,)
            ).fetchall()
            if not old_rows:
                raise HTTPException(status_code=404, detail="No sale lines were found.")

            requested = []
            requested_quantities = {}
            for number, item in enumerate(request.items, start=1):
                part_value = item.part.strip()
                part_row = conn.execute(
                    """
                    SELECT id FROM parts
                    WHERE LOWER(code)=LOWER(%s) OR LOWER(name)=LOWER(%s)
                    ORDER BY CASE WHEN LOWER(code)=LOWER(%s) THEN 0 ELSE 1 END
                    LIMIT 1
                    """,
                    (part_value, part_value, part_value)
                ).fetchone()
                if not part_row:
                    raise HTTPException(status_code=400, detail=f"Part for item {number} was not found.")
                part_id = part_row[0]
                requested_quantities[part_id] = requested_quantities.get(part_id, 0) + item.qty
                requested.append({"part_id": part_id, "qty": item.qty})

            old_quantities = {}
            for row in old_rows:
                old_quantities[row[1]] = old_quantities.get(row[1], 0) + int(row[2])

            all_part_ids = sorted(set(old_quantities) | set(requested_quantities))
            locked_parts = {}
            for part_id in all_part_ids:
                part = conn.execute(
                    """
                    SELECT id, code, name, stock, cost,
                           COALESCE(markup_mode,'global'), markup_percent,
                           COALESCE(pricing_mode,'markup'), COALESCE(selling_price,0)
                    FROM parts WHERE id=%s FOR UPDATE
                    """,
                    (part_id,)
                ).fetchone()
                if not part:
                    raise HTTPException(status_code=400, detail=f"Part ID {part_id} no longer exists.")
                locked_parts[part_id] = part

            settings_row = conn.execute(
                "SELECT setting_value FROM app_settings WHERE setting_key='global_markup_percent'"
            ).fetchone()
            global_markup = float((settings_row[0] if settings_row else "0") or 0)

            for part_id in all_part_ids:
                part = locked_parts[part_id]
                old_qty = old_quantities.get(part_id, 0)
                new_qty = requested_quantities.get(part_id, 0)
                available_after_return = int(part[3] or 0) + old_qty
                if new_qty > available_after_return:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Insufficient stock for {part[2]}. Available after return: {available_after_return}; requested: {new_qty}."
                    )

            from collections import defaultdict, deque
            old_by_part = defaultdict(deque)
            for row in old_rows:
                old_by_part[row[1]].append(row)

            today = date.today().isoformat()
            prepared = []
            for item in requested:
                part_id = item["part_id"]
                qty = item["qty"]
                if old_by_part[part_id]:
                    old = old_by_part[part_id].popleft()
                    unit_price = float(old[3] or 0)
                    unit_cost = float(old[4] or 0)
                    old_line_id = old[0]
                else:
                    part = locked_parts[part_id]
                    cost = float(part[4] or 0)
                    markup_mode = str(part[5] or "global").lower()
                    item_markup = part[6]
                    pricing_mode = str(part[7] or "markup").lower()
                    manual_price = float(part[8] or 0)
                    if pricing_mode == "manual":
                        unit_price = manual_price
                    else:
                        markup = float(item_markup) if markup_mode == "individual" and item_markup is not None else global_markup
                        unit_price = round(cost * (1 + markup / 100.0), 2)
                    if unit_price < 0:
                        raise HTTPException(status_code=400, detail=f"Selling price for {part[1]} cannot be negative.")
                    unit_cost = cost
                    old_line_id = None
                prepared.append({
                    "part_id": part_id, "qty": qty, "unit_price": unit_price,
                    "unit_cost": unit_cost, "old_line_id": old_line_id
                })

            for part_id in all_part_ids:
                adjustment = old_quantities.get(part_id, 0) - requested_quantities.get(part_id, 0)
                if adjustment:
                    conn.execute(
                        "UPDATE parts SET stock=COALESCE(stock,0)+%s WHERE id=%s",
                        (adjustment, part_id)
                    )
                    movement_type = "SALE EDIT RETURN" if adjustment > 0 else "SALE EDIT OUT"
                    conn.execute(
                        """
                        INSERT INTO stock_movements
                        (part_id,movement_type,quantity,reference,notes,movement_date,username)
                        VALUES (%s,%s,%s,%s,%s,%s,%s)
                        """,
                        (
                            part_id, movement_type, abs(adjustment),
                            f"SALE EDIT {group_id}",
                            f"User {user.get('username','')} edited released Sale #{group_id}",
                            today,
                            user.get("username", "")
                        )
                    )

            existing_by_id = {row[0]: row for row in old_rows}
            used_ids = {item["old_line_id"] for item in prepared if item["old_line_id"] is not None}
            for index, item in enumerate(prepared):
                line_id = item["old_line_id"]
                if line_id is None:
                    # Reuse an unassigned old row if available, preserving the original group anchor.
                    remaining = [row[0] for row in old_rows if row[0] not in used_ids]
                    line_id = remaining[0] if remaining else None
                if line_id is not None:
                    used_ids.add(line_id)
                    conn.execute(
                        """
                        UPDATE sales SET customer_name=%s, customer_code=%s,
                            customer_address=%s, contact_number=%s, part_id=%s,
                            quantity=%s, unit_price=%s, total=%s, release_date=%s,
                            sale_group=%s, unit_cost_at_sale=%s, payment_type=%s, notes=%s
                        WHERE id=%s
                        """,
                        (
                            customer_name, customer_code, customer_address, contact_number,
                            item["part_id"], item["qty"], item["unit_price"],
                            item["qty"] * item["unit_price"], request.release_date.isoformat(),
                            group_id, item["unit_cost"], payment_type, notes, line_id
                        )
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO sales
                        (customer_name,customer_code,customer_address,contact_number,
                         part_id,quantity,unit_price,total,release_date,sale_group,
                         unit_cost_at_sale,payment_type,notes)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        """,
                        (
                            customer_name, customer_code, customer_address, contact_number,
                            item["part_id"], item["qty"], item["unit_price"],
                            item["qty"] * item["unit_price"], request.release_date.isoformat(),
                            group_id, item["unit_cost"], payment_type, notes
                        )
                    )
            unused_ids = [row[0] for row in old_rows if row[0] not in used_ids]
            if unused_ids:
                conn.execute("DELETE FROM sales WHERE id = ANY(%s)", (unused_ids,))

        return {"success": True, "sale_id": group_id, "item_count": len(prepared),
                "message": f"Released Sale #{group_id} was updated successfully."}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Unable to update released sale. Please contact the administrator.")


@app.delete("/sales/{sale_id}")
def delete_released_sale(
    sale_id: int,
    user: dict = Depends(require_permission("delete_posted_sales"))
):
    try:
        with get_connection() as conn:
            group_row = conn.execute(
                "SELECT COALESCE(NULLIF(sale_group,0),id) FROM sales WHERE id=%s FOR UPDATE",
                (sale_id,)
            ).fetchone()
            if not group_row:
                raise HTTPException(status_code=404, detail="Released sale was not found.")
            group_id = group_row[0]
            rows = conn.execute(
                """
                SELECT id,part_id,quantity FROM sales
                WHERE COALESCE(NULLIF(sale_group,0),id)=%s
                ORDER BY id FOR UPDATE
                """,
                (group_id,)
            ).fetchall()
            if not rows:
                raise HTTPException(status_code=404, detail="No sale lines were found.")
            totals = {}
            for line_id, part_id, qty in rows:
                totals[part_id] = totals.get(part_id, 0) + int(qty)
            for part_id in sorted(totals):
                conn.execute("SELECT id FROM parts WHERE id=%s FOR UPDATE", (part_id,))
            today = date.today().isoformat()
            for part_id, qty in totals.items():
                conn.execute(
                    "UPDATE parts SET stock=COALESCE(stock,0)+%s WHERE id=%s",
                    (qty, part_id)
                )
                conn.execute(
                    """
                    INSERT INTO stock_movements
                    (part_id,movement_type,quantity,reference,notes,movement_date,username)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        part_id, "SALE REVERSAL", qty, f"SALE DELETE {group_id}",
                        f"User {user.get('username','')} deleted released Sale #{group_id}",
                        today,
                        user.get("username", "")
                    )
                )
            conn.execute(
                "DELETE FROM sales WHERE COALESCE(NULLIF(sale_group,0),id)=%s",
                (group_id,)
            )
        return {"success": True, "sale_id": group_id,
                "message": f"Released Sale #{group_id} was deleted and stock was returned."}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Unable to delete released sale. Please contact the administrator.")


# ---------------------------------------------------------
# SALES - PART SEARCH (READ ONLY)
# Requires: sales permission
# ---------------------------------------------------------

@app.get("/sales/parts")
def search_sales_parts(
    search: str = "",
    user: dict = Depends(require_permission("sales"))
):
    try:
        term = search.strip()

        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, code, name
                FROM parts
                WHERE (
                    %s = ''
                    OR code ILIKE %s
                    OR name ILIKE %s
                )
                ORDER BY code
                LIMIT 30
                """,
                (term, f"%{term}%", f"%{term}%")
            ).fetchall()

        return {
            "parts": [
                {
                    "id": row[0],
                    "code": row[1] or "",
                    "name": row[2] or ""
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not search sales parts."
        )

# ---------------------------------------------------------
# SALES - HISTORY (READ ONLY)
# Requires: sales permission
# ---------------------------------------------------------

@app.get("/sales")
def list_sales(
    user: dict = Depends(require_permission("sales"))
):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    MIN(s.id),
                    MAX(s.release_date),
                    MIN(s.customer_name),
                    MIN(s.customer_code),
                    STRING_AGG(p.code, ', '),
                    STRING_AGG(p.name, ', '),
                    SUM(s.quantity),
                    CASE
                        WHEN COUNT(DISTINCT s.unit_price) = 1
                        THEN TO_CHAR(
                            MAX(s.unit_price)::numeric,
                            'FM9999999990.00'
                        )
                        ELSE 'Multiple'
                    END,
                    SUM(s.total),
                    COALESCE(MIN(s.payment_type), 'Unspecified'),
                    MIN(s.contact_number)
                FROM sales s
                JOIN parts p ON p.id = s.part_id
                GROUP BY COALESCE(NULLIF(s.sale_group, 0), s.id)
                ORDER BY MIN(s.id) DESC
                """
            ).fetchall()

        return {
            "sales": [
                {
                    "id": row[0],
                    "release_date": row[1],
                    "customer_name": row[2] or "",
                    "customer_code": row[3] or "",
                    "part_codes": row[4] or "",
                    "part_names": row[5] or "",
                    "quantity": row[6] or 0,
                    "unit_price": row[7] or "0.00",
                    "total": float(row[8] or 0),
                    "payment_type": row[9] or "Unspecified",
                    "contact_number": row[10] or ""
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Sales history service is unavailable."
        )

# ---------------------------------------------------------
# SALES - CUSTOMER SEARCH AND LOOKUP (READ ONLY)
# Requires: sales permission
# ---------------------------------------------------------

@app.get("/sales/customers")
def search_sales_customers(
    search: str = "",
    exact: bool = False,
    by_name: bool = False,
    user: dict = Depends(require_permission("sales"))
):
    try:
        term = search.strip()

        with get_connection() as conn:
            if exact:
                if by_name:
                    rows = conn.execute(
                        """
                        SELECT customer_code, customer_name, address, contact_number
                        FROM customers
                        WHERE LOWER(customer_name) = LOWER(%s)
                        ORDER BY customer_name
                        LIMIT 1
                        """,
                        (term,)
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT customer_code, customer_name, address, contact_number
                        FROM customers
                        WHERE LOWER(customer_code) = LOWER(%s)
                        ORDER BY customer_name
                        LIMIT 1
                        """,
                        (term,)
                    ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT customer_code, customer_name, address, contact_number
                    FROM customers
                    WHERE (
                        %s = ''
                        OR customer_code ILIKE %s
                        OR customer_name ILIKE %s
                    )
                    ORDER BY customer_name
                    LIMIT 30
                    """,
                    (term, f"%{term}%", f"%{term}%")
                ).fetchall()

        return {
            "customers": [
                {
                    "customer_code": row[0] or "",
                    "customer_name": row[1] or "",
                    "address": row[2] or "",
                    "contact_number": row[3] or ""
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Customer lookup service is unavailable."
        )

# SALES - RELEASED SALE DETAILS (READ ONLY)
# Requires: sales permission
# ------------------------------------------------------

@app.get("/sales/{sale_id}")
def get_released_sale(
    sale_id: int,
    user: dict = Depends(require_permission("sales"))
):
    try:
        with get_connection() as conn:
            group_row = conn.execute(
                "SELECT COALESCE(NULLIF(sale_group, 0), id) FROM sales WHERE id=%s",
                (sale_id,)
            ).fetchone()
            if not group_row:
                raise HTTPException(status_code=404, detail="Released sale was not found.")

            group_id = group_row[0]
            rows = conn.execute(
                """
                SELECT
                    s.id,
                    s.release_date,
                    s.customer_name,
                    s.customer_code,
                    s.customer_address,
                    s.contact_number,
                    s.payment_type,
                    COALESCE(s.notes, ''),
                    p.code,
                    p.name,
                    s.quantity,
                    s.unit_price,
                    s.total
                FROM sales s
                JOIN parts p ON p.id = s.part_id
                WHERE COALESCE(NULLIF(s.sale_group, 0), s.id)=%s
                ORDER BY s.id
                """,
                (group_id,)
            ).fetchall()

        if not rows:
            raise HTTPException(status_code=404, detail="No sale lines were found.")

        first = rows[0]
        return {
            "sale_id": group_id,
            "release_date": str(first[1]),
            "customer_name": first[2] or "",
            "customer_code": first[3] or "",
            "customer_address": first[4] or "",
            "contact_number": first[5] or "",
            "payment_type": first[6] or "Cash",
            "notes": first[7] or "",
            "items": [
                {
                    "part": row[8] or "",
                    "part_name": row[9] or "",
                    "qty": int(row[10] or 0),
                    "unit_price": float(row[11] or 0),
                    "total": float(row[12] or 0)
                }
                for row in rows
            ]
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Released sale details service is unavailable."
        )

# SUPPLIERS - READ ONLY
# Requires: orders permission
# ---------------------------------------------------------

@app.get("/suppliers")
def list_suppliers(
    search: str = "",
    user: dict = Depends(require_permission("orders"))
):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    supplier_name,
                    supplier_code,
                    address,
                    phone_number
                FROM suppliers
                WHERE (
                    %s = ''
                    OR supplier_name ILIKE %s
                    OR supplier_code ILIKE %s
                )
                ORDER BY supplier_name
                LIMIT 30
                """,
                (
                    search.strip(),
                    f"%{search.strip()}%",
                    f"%{search.strip()}%"
                )
            ).fetchall()

        suppliers = []

        for row in rows:
            suppliers.append({
                "supplier_name": row[0] or "",
                "supplier_code": row[1] or "",
                "address": row[2] or "",
                "phone_number": row[3] or ""
            })

        return {"suppliers": suppliers}

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve suppliers."
        )
# ---------------------------------------------------------
# SUPPLIERS - MANAGEMENT LIST
# Requires: suppliers permission
# ---------------------------------------------------------

@app.get("/suppliers/manage")
def manage_suppliers_list(
    search: str = "",
    user: dict = Depends(require_permission("suppliers"))
):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    id,
                    supplier_code,
                    supplier_name,
                    address,
                    phone_number
                FROM suppliers
                WHERE (
                    %s = ''
                    OR supplier_name ILIKE %s
                    OR supplier_code ILIKE %s
                )
                ORDER BY supplier_name
                LIMIT 100
                """,
                (
                    search.strip(),
                    f"%{search.strip()}%",
                    f"%{search.strip()}%"
                )
            ).fetchall()

        return {
            "suppliers": [
                {
                    "id": row[0],
                    "supplier_code": row[1] or "",
                    "supplier_name": row[2] or "",
                    "address": row[3] or "",
                    "phone_number": row[4] or ""
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve supplier records."
        )


# ---------------------------------------------------------
# SUPPLIERS - ADD
# Requires: suppliers permission
# ---------------------------------------------------------

@app.post("/suppliers")
def add_supplier(
    request: SupplierRequest,
    user: dict = Depends(require_permission("suppliers"))
):
    try:
        code = request.code.strip()
        name = request.name.strip()

        if not code or not name:
            raise HTTPException(
                status_code=400,
                detail="Supplier Code and Supplier Name are required."
            )

        with get_connection() as conn:
            row = conn.execute(
                """
                INSERT INTO suppliers
                    (supplier_code, supplier_name, address, phone_number)
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (
                    code,
                    name,
                    request.address.strip(),
                    request.phone.strip()
                )
            ).fetchone()

        return {
            "id": row[0],
            "message": "Supplier added successfully."
        }

    except HTTPException:
        raise
    except Exception as err:
        from psycopg.errors import UniqueViolation

        if isinstance(err, UniqueViolation):
            raise HTTPException(
                status_code=409,
                detail="Supplier Code or Supplier Name already exists."
            )

        raise HTTPException(
            status_code=503,
            detail="Could not add supplier."
        )
# ---------------------------------------------------------
# SUPPLIERS - UPDATE
# Requires: suppliers permission
# ---------------------------------------------------------

@app.put("/suppliers/{supplier_id}")
def update_supplier(
    supplier_id: int,
    request: SupplierUpdateRequest,
    user: dict = Depends(require_permission("suppliers"))
):
    try:
        code = request.code.strip()
        name = request.name.strip()

        if not code or not name:
            raise HTTPException(
                status_code=400,
                detail="Supplier Code and Supplier Name are required."
            )

        with get_connection() as conn:
            row = conn.execute(
                """
                UPDATE suppliers
                SET
                    supplier_code = %s,
                    supplier_name = %s,
                    address = %s,
                    phone_number = %s
                WHERE id = %s
                RETURNING id
                """,
                (
                    code,
                    name,
                    request.address.strip(),
                    request.phone.strip(),
                    supplier_id
                )
            ).fetchone()

            if not row:
                raise HTTPException(
                    status_code=404,
                    detail="Supplier not found."
                )

        return {
            "id": row[0],
            "message": "Supplier updated successfully."
        }

    except HTTPException:
        raise
    except Exception as err:
        from psycopg.errors import UniqueViolation

        if isinstance(err, UniqueViolation):
            raise HTTPException(
                status_code=409,
                detail="Supplier Code or Supplier Name already exists."
            )

        raise HTTPException(
            status_code=503,
            detail="Could not update supplier."
        )


# ---------------------------------------------------------
# SUPPLIERS - DELETE
# Requires: suppliers permission
# ---------------------------------------------------------

@app.delete("/suppliers/{supplier_id}")
def delete_supplier(
    supplier_id: int,
    user: dict = Depends(require_permission("suppliers"))
):
    try:
        with get_connection() as conn:
            supplier = conn.execute(
                """
                SELECT supplier_name
                FROM suppliers
                WHERE id = %s
                """,
                (supplier_id,)
            ).fetchone()

            if not supplier:
                raise HTTPException(
                    status_code=404,
                    detail="Supplier not found."
                )

            linked_order = conn.execute(
                """
                SELECT 1
                FROM orders
                WHERE LOWER(supplier) = LOWER(%s)
                LIMIT 1
                """,
                (supplier[0],)
            ).fetchone()

            if linked_order:
                raise HTTPException(
                    status_code=409,
                    detail="This supplier is used by a Purchase Order and cannot be deleted."
                )

            conn.execute(
                "DELETE FROM suppliers WHERE id = %s",
                (supplier_id,)
            )

        return {
            "id": supplier_id,
            "message": "Supplier deleted successfully."
        }

    except HTTPException:
        raise
    except Exception as err:
        from psycopg.errors import ForeignKeyViolation

        if isinstance(err, ForeignKeyViolation):
            raise HTTPException(
                status_code=409,
                detail="This supplier is linked to existing records and cannot be deleted."
            )

        raise HTTPException(
            status_code=503,
            detail="Could not delete supplier."
        )
@app.post("/orders")
def add_order(
    request: AddOrderRequest,
    user: dict = Depends(require_permission("orders"))
):
    po = request.po.strip()
    supplier_name = request.supplier.strip()

    if not po or not supplier_name:
        raise HTTPException(
            status_code=400,
            detail="P.O. number and supplier are required."
        )

    order_date_value = (
        request.order_date.isoformat()
        if request.order_date
        else date.today().isoformat()
    )

    expected_date_value = (
        request.expected_date.isoformat()
        if request.expected_date
        else None
    )

    try:
        with get_connection() as conn:
            part = conn.execute(
                "SELECT id FROM parts WHERE id = %s",
                (request.part_id,)
            ).fetchone()

            if not part:
                raise HTTPException(status_code=404, detail="Part not found.")

            supplier = conn.execute(
                """
                SELECT supplier_name, supplier_code, address, phone_number
                FROM suppliers
                WHERE LOWER(supplier_name) = LOWER(%s)
                """,
                (supplier_name,)
            ).fetchone()

            if not supplier:
                raise HTTPException(status_code=400, detail="Select a registered supplier.")

            order_type = request.order_type
            customer_id = request.customer_id
            customer_code = ""
            customer_name = ""

            if order_type == "Customer Order":
                if not customer_id:
                    raise HTTPException(status_code=400, detail="Select a customer for this Customer Order.")

                customer = conn.execute(
                    """
                    SELECT id, customer_code, customer_name
                    FROM customers
                    WHERE id = %s
                    """,
                    (customer_id,)
                ).fetchone()

                if not customer:
                    raise HTTPException(status_code=404, detail="Selected customer was not found.")

                customer_id = customer[0]
                customer_code = customer[1] or ""
                customer_name = customer[2] or ""
            elif customer_id is not None:
                raise HTTPException(status_code=400, detail="Replenishment orders cannot have a customer.")

            existing = conn.execute(
                """
                SELECT confirmed, sent, supplier, order_date, expected_date,
                       COALESCE(order_type, 'Replenishment'), customer_id
                FROM orders
                WHERE po = %s
                LIMIT 1
                """,
                (po,)
            ).fetchone()

            if existing:
                if existing[1]:
                    raise HTTPException(
                        status_code=409,
                        detail="This P.O. has already been sent and cannot be edited."
                    )

                if (existing[2] or "").casefold() != supplier[0].casefold():
                    raise HTTPException(
                        status_code=400,
                        detail="All items in one P.O. must use the same supplier."
                    )

                if (
                    existing[3] != order_date_value
                    or existing[4] != expected_date_value
                ):
                    raise HTTPException(
                        status_code=400,
                        detail="All items in one P.O. must use the same order and expected dates."
                    )

                if (existing[5] or "Replenishment") != order_type:
                    raise HTTPException(
                        status_code=400,
                        detail="All items in one P.O. must have the same order purpose."
                    )

                if existing[6] != customer_id:
                    raise HTTPException(
                        status_code=400,
                        detail="All items in one P.O. must use the same customer."
                    )

                confirmed_value = existing[0]
            else:
                confirmed_value = 0

            result = conn.execute(
                """
                INSERT INTO orders (
                    po,
                    part_id,
                    supplier,
                    supplier_code,
                    supplier_address,
                    supplier_phone,
                    qty_ordered,
                    unit_cost,
                    order_date,
                    expected_date,
                    order_type,
                    customer_id,
                    customer_code,
                    customer_name,
                    confirmed,
                    sent
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, 0
                )
                RETURNING id
                """,
                (
                    po,
                    request.part_id,
                    supplier[0],
                    supplier[1] or "",
                    supplier[2] or "",
                    supplier[3] or "",
                    request.qty_ordered,
                    request.unit_cost,
                    order_date_value,
                    expected_date_value,
                    order_type,
                    customer_id,
                    customer_code,
                    customer_name,
                    confirmed_value
                )
            )

            order_id = result.fetchone()[0]

        return {
            "message": "Purchase Order item added successfully.",
            "order_id": order_id,
            "po": po
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to add the Purchase Order item."
        )



@app.post("/orders/{po}/send")
def send_purchase_order(
    po: str,
    user: dict = Depends(require_permission("orders"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*), MIN(confirmed), MAX(sent)
                FROM orders
                WHERE po = %s
                """,
                (po,)
            ).fetchone()

            if not row or row[0] == 0:
                raise HTTPException(
                    status_code=404,
                    detail="This P.O. has no items."
                )

            if not row[1]:
                raise HTTPException(
                    status_code=409,
                    detail="Confirm the P.O. before sending it."
                )

            if row[2]:
                raise HTTPException(
                    status_code=409,
                    detail="This P.O. has already been sent."
                )

            conn.execute(
                "UPDATE orders SET sent = 1 WHERE po = %s",
                (po,)
            )

        return {
            "po": po,
            "sent": True,
            "message": f"Purchase Order {po} has been sent."
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not send Purchase Order."
        )


@app.post("/orders/{po}/confirm")
def confirm_purchase_order(
    po: str,
    user: dict = Depends(require_permission("orders"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*), MIN(confirmed), MAX(sent),
                       COALESCE(SUM(qty_received), 0)
                FROM orders
                WHERE po = %s
                """,
                (po,)
            ).fetchone()

            if not row or row[0] == 0:
                raise HTTPException(
                    status_code=404,
                    detail="This P.O. has no items."
                )

            if row[2]:
                raise HTTPException(
                    status_code=409,
                    detail="This P.O. has already been sent."
                )

            if row[1]:
                raise HTTPException(
                    status_code=409,
                    detail="This P.O. is already confirmed."
                )

            conn.execute(
                "UPDATE orders SET confirmed = 1 WHERE po = %s",
                (po,)
            )

        return {
            "po": po,
            "confirmed": True,
            "message": f"Purchase Order {po} has been confirmed."
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not confirm Purchase Order."
        )

@app.delete("/orders/items/{order_id}")
def delete_order_item(
    order_id: int,
    user: dict = Depends(require_permission("orders"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT sent, qty_received
                FROM orders
                WHERE id = %s
                """,
                (order_id,)
            ).fetchone()

            if not row:
                raise HTTPException(
                    status_code=404,
                    detail="Order item not found."
                )

            if row[0]:
                raise HTTPException(
                    status_code=409,
                    detail="Sent P.O.s cannot be changed."
                )

            if row[1]:
                raise HTTPException(
                    status_code=409,
                    detail="An item with receipts cannot be removed."
                )

            conn.execute(
                "DELETE FROM orders WHERE id = %s",
                (order_id,)
            )

        return {
            "order_id": order_id,
            "message": "Purchase Order item deleted successfully."
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to delete Purchase Order item."
        )
@app.put("/orders/items/{order_id}")
def update_order_item(
    order_id: int,
    request: AddOrderRequest,
    user: dict = Depends(require_permission("orders"))
):
    try:
        with get_connection() as conn:
            old = conn.execute(
                "SELECT po, qty_received, sent FROM orders WHERE id = %s",
                (order_id,)
            ).fetchone()

            if not old:
                raise HTTPException(status_code=404, detail="P.O. item not found.")
            if old[2]:
                raise HTTPException(status_code=409, detail="Sent P.O.s cannot be edited.")
            if request.po.strip() != old[0]:
                raise HTTPException(status_code=400, detail="Changing the P.O. number is not allowed.")
            if request.qty_ordered < int(old[1] or 0):
                raise HTTPException(status_code=400, detail="Ordered quantity cannot be lower than quantity already received.")

            supplier = conn.execute(
                """
                SELECT supplier_name, supplier_code, address, phone_number
                FROM suppliers WHERE LOWER(supplier_name) = LOWER(%s)
                """,
                (request.supplier.strip(),)
            ).fetchone()
            if not supplier:
                raise HTTPException(status_code=400, detail="Select a registered supplier.")

            if not conn.execute("SELECT id FROM parts WHERE id = %s", (request.part_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Part not found.")

            customer_id = request.customer_id
            customer_code = ""
            customer_name = ""
            if request.order_type == "Customer Order":
                if not customer_id:
                    raise HTTPException(status_code=400, detail="Select a customer for this Customer Order.")
                customer = conn.execute(
                    "SELECT id, customer_code, customer_name FROM customers WHERE id = %s",
                    (customer_id,)
                ).fetchone()
                if not customer:
                    raise HTTPException(status_code=404, detail="Selected customer was not found.")
                customer_id, customer_code, customer_name = customer[0], customer[1] or "", customer[2] or ""
            elif customer_id is not None:
                raise HTTPException(status_code=400, detail="Replenishment orders cannot have a customer.")

            order_date_value = request.order_date.isoformat() if request.order_date else date.today().isoformat()
            expected_date_value = request.expected_date.isoformat() if request.expected_date else None

            other = conn.execute(
                """
                SELECT supplier, order_date, expected_date,
                       COALESCE(order_type, 'Replenishment'), customer_id
                FROM orders WHERE po = %s AND id <> %s LIMIT 1
                """,
                (old[0], order_id)
            ).fetchone()

            if other:
                if (other[0] or "").casefold() != supplier[0].casefold():
                    raise HTTPException(status_code=400, detail="All items in one P.O. must use the same supplier.")
                if other[1] != order_date_value or other[2] != expected_date_value:
                    raise HTTPException(status_code=400, detail="All items in one P.O. must use the same order and expected dates.")
                if (other[3] or "Replenishment") != request.order_type:
                    raise HTTPException(status_code=400, detail="All items in one P.O. must have the same order purpose.")
                if other[4] != customer_id:
                    raise HTTPException(status_code=400, detail="All items in one P.O. must use the same customer.")

            conn.execute(
                """
                UPDATE orders SET
                    part_id = %s, supplier = %s, supplier_code = %s,
                    supplier_address = %s, supplier_phone = %s,
                    qty_ordered = %s, unit_cost = %s,
                    order_date = %s, expected_date = %s,
                    order_type = %s, customer_id = %s,
                    customer_code = %s, customer_name = %s
                WHERE id = %s
                """,
                (
                    request.part_id, supplier[0], supplier[1] or "",
                    supplier[2] or "", supplier[3] or "",
                    request.qty_ordered, request.unit_cost,
                    order_date_value, expected_date_value,
                    request.order_type, customer_id, customer_code,
                    customer_name, order_id
                )
            )

        return {"message": "Purchase Order item updated successfully.", "order_id": order_id, "po": old[0]}

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Unable to update the Purchase Order item.")
@app.get("/customer-orders/customers")
def search_customer_order_customers(
    search: str = "",
    exact: bool = False,
    by_name: bool = False,
    user: dict = Depends(require_permission("customer_orders"))
):
    try:
        term = search.strip()

        with get_connection() as conn:
            if exact:
                if by_name:
                    rows = conn.execute(
                        """
                        SELECT customer_code, customer_name,
                               address, contact_number
                        FROM customers
                        WHERE LOWER(customer_name) = LOWER(%s)
                        ORDER BY customer_name
                        LIMIT 1
                        """,
                        (term,)
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT customer_code, customer_name,
                               address, contact_number
                        FROM customers
                        WHERE LOWER(customer_code) = LOWER(%s)
                        ORDER BY customer_name
                        LIMIT 1
                        """,
                        (term,)
                    ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT customer_code, customer_name,
                           address, contact_number
                    FROM customers
                    WHERE (
                        %s = ''
                        OR customer_code ILIKE %s
                        OR customer_name ILIKE %s
                    )
                    ORDER BY customer_name
                    LIMIT 30
                    """,
                    (term, f"%{term}%", f"%{term}%")
                ).fetchall()

        return {
            "customers": [
                {
                    "customer_code": row[0] or "",
                    "customer_name": row[1] or "",
                    "address": row[2] or "",
                    "contact_number": row[3] or ""
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Customer order customer lookup is unavailable."
        )


@app.post("/customer-orders")
def create_customer_order(
    request: CustomerOrderRequest,
    user: dict = Depends(require_permission("customer_orders"))
):
    try:
        with get_connection() as conn:
            customer = conn.execute(
                """
                SELECT customer_code, customer_name,
                       address, contact_number
                FROM customers
                WHERE LOWER(customer_code) = LOWER(%s)
                LIMIT 1
                """,
                (request.customer_code.strip(),)
            ).fetchone()

            if not customer:
                raise HTTPException(
                    status_code=400,
                    detail="Customer is not registered in Customer Management."
                )

            part = conn.execute(
                """
                SELECT
                    id,
                    code,
                    cost,
                    COALESCE(markup_mode, 'global'),
                    markup_percent,
                    COALESCE(pricing_mode, 'markup'),
                    COALESCE(selling_price, 0)
                FROM parts
                WHERE LOWER(code) = LOWER(%s)
                  AND COALESCE(is_active, 1) = 1
                FOR UPDATE
                """,
                (request.part.strip(),)
            ).fetchone()

            if not part:
                raise HTTPException(
                    status_code=400,
                    detail="Part code was not found or is inactive."
                )

            settings_row = conn.execute(
                """
                SELECT setting_value
                FROM app_settings
                WHERE setting_key = %s
                """,
                ("global_markup_percent",)
            ).fetchone()

            global_markup = float(
                (settings_row[0] if settings_row else "0") or 0
            )

            cost = float(part[2] or 0)
            markup_mode = str(part[3] or "global").lower()
            item_markup = part[4]
            pricing_mode = str(part[5] or "markup").lower()
            manual_price = float(part[6] or 0)

            if pricing_mode == "manual":
                selling_price = manual_price
            else:
                if markup_mode == "individual" and item_markup is not None:
                    markup = float(item_markup)
                else:
                    markup = global_markup

                selling_price = round(
                    cost * (1 + markup / 100.0),
                    2
                )

            if selling_price < 0:
                raise HTTPException(
                    status_code=400,
                    detail="Selling price cannot be negative."
                )

            total = round(request.quantity * selling_price, 2)

            result = conn.execute(
                """
                INSERT INTO customer_orders (
                    customer_code,
                    customer_name,
                    customer_address,
                    contact_number,
                    part_id,
                    quantity,
                    unit_price,
                    total,
                    order_date,
                    status
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, 'Pending'
                )
                RETURNING id
                """,
                (
                    customer[0],
                    customer[1],
                    customer[2] or "",
                    customer[3] or "",
                    part[0],
                    request.quantity,
                    selling_price,
                    total,
                    date.today()
                )
            )

            order_id = result.fetchone()[0]

        return {
            "message": "Customer order saved successfully.",
            "order_id": order_id,
            "unit_price": selling_price,
            "total": total,
            "status": "Pending",
            "stock_deducted": False
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to save the customer order."
        )


@app.get("/customer-orders")
def get_customer_orders(
    user: dict = Depends(require_permission("customer_orders"))
):
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    o.id,
                    o.order_date,
                    o.customer_code,
                    o.customer_name,
                    p.code,
                    o.quantity,
                    o.unit_price,
                    o.total,
                    o.status
                FROM customer_orders o
                JOIN parts p ON p.id = o.part_id
                ORDER BY o.id DESC
                """
            ).fetchall()

        return {
            "orders": [
                {
                    "id": row[0],
                    "order_date": row[1],
                    "customer_code": row[2] or "",
                    "customer_name": row[3] or "",
                    "part_code": row[4] or "",
                    "quantity": row[5],
                    "unit_price": float(row[6] or 0),
                    "total": float(row[7] or 0),
                    "status": row[8] or ""
                }
                for row in rows
            ]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Customer order history is unavailable."
        )


@app.get("/customer-orders/{order_id}")
def get_customer_order(
    order_id: int,
    user: dict = Depends(require_permission("customer_orders"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT
                    o.id,
                    o.order_date,
                    o.customer_name,
                    o.customer_code,
                    o.customer_address,
                    o.contact_number,
                    p.code,
                    p.name,
                    o.quantity,
                    o.unit_price,
                    o.total,
                    o.status
                FROM customer_orders o
                JOIN parts p ON p.id = o.part_id
                WHERE o.id = %s
                """,
                (order_id,)
            ).fetchone()

        if not row:
            raise HTTPException(
                status_code=404,
                detail="Customer order was not found."
            )

        return {
            "id": row[0],
            "order_date": row[1],
            "customer_name": row[2] or "",
            "customer_code": row[3] or "",
            "customer_address": row[4] or "",
            "contact_number": row[5] or "",
            "part_code": row[6] or "",
            "part_name": row[7] or "",
            "quantity": row[8],
            "unit_price": float(row[9] or 0),
            "total": float(row[10] or 0),
            "status": row[11] or ""
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve the customer order."
        )


@app.put("/customer-orders/{order_id}/complete")
def complete_customer_order(
    order_id: int,
    user: dict = Depends(require_permission("customer_orders"))
):
    try:
        with get_connection() as conn:
            result = conn.execute(
                """
                UPDATE customer_orders
                SET status = 'Completed'
                WHERE id = %s
                  AND status = 'Pending'
                RETURNING id
                """,
                (order_id,)
            )

            completed = result.fetchone()

            if not completed:
                existing = conn.execute(
                    """
                    SELECT status
                    FROM customer_orders
                    WHERE id = %s
                    """,
                    (order_id,)
                ).fetchone()

                if not existing:
                    raise HTTPException(
                        status_code=404,
                        detail="Customer order was not found."
                    )

                raise HTTPException(
                    status_code=409,
                    detail="Only pending customer orders can be completed."
                )

        return {
            "message": "Customer order marked as Completed.",
            "order_id": order_id,
            "status": "Completed"
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to complete the customer order."
        )


@app.get("/customer-orders/parts")
def search_customer_order_parts(
    search: str = "",
    user: dict = Depends(require_permission("customer_orders"))
):
    try:
        term = search.strip()

        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    id,
                    code,
                    name,
                    cost,
                    COALESCE(markup_mode, 'global'),
                    markup_percent,
                    COALESCE(pricing_mode, 'markup'),
                    COALESCE(selling_price, 0)
                FROM parts
                WHERE COALESCE(is_active, 1) = 1
                  AND (
                      %s = ''
                      OR code ILIKE %s
                      OR name ILIKE %s
                  )
                ORDER BY code
                LIMIT 100
                """,
                (term, f"%{term}%", f"%{term}%")
            ).fetchall()

            settings_row = conn.execute(
                """
                SELECT setting_value
                FROM app_settings
                WHERE setting_key = %s
                """,
                ("global_markup_percent",)
            ).fetchone()

        global_markup = float(
            (settings_row[0] if settings_row else "0") or 0
        )

        parts = []

        for row in rows:
            cost = float(row[3] or 0)
            markup_mode = str(row[4] or "global").lower()
            item_markup = row[5]
            pricing_mode = str(row[6] or "markup").lower()
            manual_price = float(row[7] or 0)

            if pricing_mode == "manual":
                selling_price = manual_price
            else:
                markup = (
                    float(item_markup)
                    if markup_mode == "individual" and item_markup is not None
                    else global_markup
                )
                selling_price = round(
                    cost * (1 + markup / 100.0),
                    2
                )

            parts.append({
                "id": row[0],
                "code": row[1] or "",
                "name": row[2] or "",
                "selling_price": selling_price
            })

        return {"parts": parts}

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Customer order part lookup is unavailable."
        )


# ---------------------------------------------------------
# CUSTOMER MANAGEMENT API
# ---------------------------------------------------------

class CustomerRequest(BaseModel):
    customer_code: str = Field(min_length=1, max_length=100)
    customer_name: str = Field(min_length=1, max_length=200)
    address: str = Field(default="", max_length=500)
    contact_number: str = Field(default="", max_length=100)
    email: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=2000)


@app.get("/customers")
def get_customers(
    search: str = "",
    user: dict = Depends(require_permission("customers"))
):
    try:
        term = search.strip()
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, customer_code, customer_name, address,
                       contact_number, email, notes
                FROM customers
                WHERE customer_code ILIKE %s
                   OR customer_name ILIKE %s
                   OR contact_number ILIKE %s
                ORDER BY customer_name
                """,
                (f"%{term}%", f"%{term}%", f"%{term}%")
            ).fetchall()

        return {
            "customers": [
                {
                    "id": row[0],
                    "customer_code": row[1] or "",
                    "customer_name": row[2] or "",
                    "address": row[3] or "",
                    "contact_number": row[4] or "",
                    "email": row[5] or "",
                    "notes": row[6] or ""
                }
                for row in rows
            ]
        }
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Customer records are currently unavailable."
        )


@app.get("/customers/{customer_id}")
def get_customer(
    customer_id: int,
    user: dict = Depends(require_permission("customers"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT id, customer_code, customer_name, address,
                       contact_number, email, notes
                FROM customers
                WHERE id = %s
                """,
                (customer_id,)
            ).fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Customer not found.")

        return {
            "id": row[0],
            "customer_code": row[1] or "",
            "customer_name": row[2] or "",
            "address": row[3] or "",
            "contact_number": row[4] or "",
            "email": row[5] or "",
            "notes": row[6] or ""
        }
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve the customer record."
        )


@app.post("/customers")
def create_customer(
    request: CustomerRequest,
    user: dict = Depends(require_permission("add_customers"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                INSERT INTO customers (
                    customer_code, customer_name, address,
                    contact_number, email, notes
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    request.customer_code.strip(),
                    request.customer_name.strip(),
                    request.address.strip(),
                    request.contact_number.strip(),
                    request.email.strip(),
                    request.notes.strip()
                )
            ).fetchone()

        return {"id": row[0], "message": "Customer created successfully."}

    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505":
            raise HTTPException(
                status_code=409,
                detail="That customer code already exists."
            )
        raise HTTPException(
            status_code=503,
            detail="Could not create the customer record."
        )


@app.put("/customers/{customer_id}")
def update_customer(
    customer_id: int,
    request: CustomerRequest,
    user: dict = Depends(require_permission("edit_customers"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                UPDATE customers
                SET customer_code = %s,
                    customer_name = %s,
                    address = %s,
                    contact_number = %s,
                    email = %s,
                    notes = %s
                WHERE id = %s
                RETURNING id
                """,
                (
                    request.customer_code.strip(),
                    request.customer_name.strip(),
                    request.address.strip(),
                    request.contact_number.strip(),
                    request.email.strip(),
                    request.notes.strip(),
                    customer_id
                )
            ).fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Customer not found.")

        return {"id": row[0], "message": "Customer updated successfully."}

    except HTTPException:
        raise
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505":
            raise HTTPException(
                status_code=409,
                detail="That customer code is already assigned to another customer."
            )
        raise HTTPException(
            status_code=503,
            detail="Could not update the customer record."
        )


@app.delete("/customers/{customer_id}")
def delete_customer(
    customer_id: int,
    user: dict = Depends(require_permission("delete_customers"))
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                "DELETE FROM customers WHERE id = %s RETURNING id",
                (customer_id,)
            ).fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Customer not found.")

        return {"message": "Customer deleted successfully."}

    except HTTPException:
        raise
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23503":
            raise HTTPException(
                status_code=409,
                detail="This customer is linked to existing records and cannot be deleted."
            )
        raise HTTPException(
            status_code=503,
            detail="Could not delete the customer record."
        )


# ------------------------------------------------------
# REPORTS - INVENTORY
# Requires: inventory permission
# ------------------------------------------------------

@app.get("/reports/inventory")
def get_inventory_report(
    user: dict = Depends(require_permission("inventory"))
):
    query = """
        SELECT
            p.code,
            p.name,
            p.category,
            p.unit,
            p.stock,
            p.reorder_level,
            ROUND((
                p.cost / (
                    1 + CAST(COALESCE(
                        (SELECT setting_value
                         FROM app_settings
                         WHERE setting_key = 'vat_percent'),
                        '12'
                    ) AS REAL) / 100.0
                )
            )::numeric, 2) AS cost_without_vat,
            p.cost AS cost_with_vat,
            CASE
                WHEN p.pricing_mode = 'manual' THEN 'manual'
                ELSE p.markup_mode
            END AS markup_type,
            CASE
                WHEN p.pricing_mode = 'manual' THEN NULL
                WHEN p.markup_mode = 'individual'
                     AND p.markup_percent IS NOT NULL
                    THEN p.markup_percent
                ELSE CAST(COALESCE(
                    (SELECT setting_value
                     FROM app_settings
                     WHERE setting_key = 'global_markup_percent'),
                    '0'
                ) AS REAL)
            END AS effective_markup,
            CASE
                WHEN p.pricing_mode = 'manual' THEN p.selling_price
                ELSE ROUND((
                    p.cost * (
                        1 + (
                            CASE
                                WHEN p.markup_mode = 'individual'
                                     AND p.markup_percent IS NOT NULL
                                    THEN p.markup_percent
                                ELSE CAST(COALESCE(
                                    (SELECT setting_value
                                     FROM app_settings
                                     WHERE setting_key = 'global_markup_percent'),
                                    '0'
                                ) AS REAL)
                            END
                        ) / 100.0
                    )
                )::numeric, 2)
            END AS selling_price
        FROM parts p
        ORDER BY p.name
    """

    headers = [
        "Part Code", "Part Name", "Category", "Unit", "Stock",
        "Reorder Level", "Cost Without VAT", "Cost With VAT",
        "Markup Type", "Effective Markup %", "Selling Price"
    ]

    try:
        with get_connection() as conn:
            rows = conn.execute(query).fetchall()

        return {
            "headers": headers,
            "rows": [list(row) for row in rows]
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve the inventory report."
        )
