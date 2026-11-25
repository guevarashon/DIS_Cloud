from pathlib import Path
import shutil

path = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
source = path.read_text(encoding="utf-8")

old = '''        with connect() as c:
            parts = c.execute(
                "SELECT COUNT(*) FROM parts"
            ).fetchone()[0]

            open_orders = c.execute(
                "SELECT COUNT(*) FROM orders WHERE qty_received < qty_ordered"
            ).fetchone()[0]

            low = c.execute(
                "SELECT COUNT(*) FROM parts WHERE stock <= reorder_level"
            ).fetchone()[0]

            received = c.execute(
                "SELECT COALESCE(SUM(qty),0) FROM receipts WHERE received_date=%s",
                (date.today().isoformat(),)
            ).fetchone()[0]
'''

new = '''        try:
            summary = api_request(
                "/dashboard/summary",
                token=self.api_token
            )
            parts = summary["total_parts"]
            open_orders = summary["open_orders"]
            low = summary["low_stock"]
            received = summary["received_today"]
        except Exception as err:
            messagebox.showerror(
                "Dashboard Error",
                str(err),
                parent=self.root
            )
            return
'''

if source.count(old) != 1:
    raise SystemExit(
        "Patch stopped: expected exactly one matching dashboard SQL block."
    )

backup = path.with_name("DIS_Neon.py.before_dashboard_api")
if not backup.exists():
    shutil.copy2(path, backup)
    print("Backup created:", backup)

source = source.replace(old, new, 1)
path.write_text(source, encoding="utf-8")

print("Desktop dashboard now uses the authenticated API.")