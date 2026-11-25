from pathlib import Path

path = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Backend\main.py")
source = path.read_text(encoding="utf-8")

marker = '@app.get("/health")'

endpoint = '''@app.get("/dashboard/summary")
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
                "SELECT COALESCE(SUM(qty), 0) FROM receipts WHERE received_date = CURRENT_DATE"
            ).fetchone()[0]

        return {
            "total_parts": parts,
            "open_orders": open_orders,
            "low_stock": low_stock,
            "received_today": received_today
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Dashboard summary service is unavailable."
        )


'''

if source.count(marker) != 1:
    raise SystemExit("Patch stopped: expected exactly one health endpoint marker.")

if '"/dashboard/summary"' in source:
    raise SystemExit("Patch stopped: dashboard endpoint already exists.")

source = source.replace(marker, endpoint + marker, 1)
path.write_text(source, encoding="utf-8")

print("Dashboard summary endpoint added.")