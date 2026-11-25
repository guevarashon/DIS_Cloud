from pathlib import Path

path = Path("DIS_Neon.py")
lines = path.read_text(encoding="utf-8").splitlines()

replacements = {
    "nav_items = [": 'nav_items = [("Dashboard", self.home, None)]',
    "nav_items.extend(": 'nav_items.extend((f"{label}", page, permission) for label, page, permission in page_options)',
}

for i, line in enumerate(lines):
    stripped = line.strip()

    if stripped.startswith("nav_items = ["):
        lines[i] = "        " + replacements["nav_items = ["]
    elif stripped.startswith("nav_items.extend("):
        lines[i] = "        " + replacements["nav_items.extend("]
    elif stripped.startswith('("') and "PARTS INVENTORY" in line:
        lines[i] = '            ("PARTS INVENTORY", "View, add and update stock", self.inventory, "#667b70"),'
    elif stripped.startswith('("') and "PURCHASE ORDERS" in line:
        lines[i] = '            ("PURCHASE ORDERS", "Create and track supplier P.O.s", self.orders, "#667786"),'
    elif stripped.startswith('("') and "PARTS RECEIVING" in line:
        lines[i] = '            ("PARTS RECEIVING", "Receive ordered stock", self.receiving, "#687e80"),'
    elif stripped.startswith('("') and "ITEM RELEASE / SALES" in line:
        lines[i] = '            ("ITEM RELEASE / SALES", "Release items and record sales", self.sales, "#8a8069"),'
    elif stripped.startswith('("') and "CUSTOMER ORDERS" in line:
        lines[i] = '            ("CUSTOMER ORDERS", "Manage customer requests", self.customer_orders, "#777481"),'
    elif stripped.startswith('("') and "CUSTOMERS" in line:
        lines[i] = '            ("CUSTOMERS", "Manage customer records", self.customers, "#697f87"),'
    elif stripped.startswith('("') and "SUPPLIERS" in line:
        lines[i] = '            ("SUPPLIERS", "Manage supplier records", self.suppliers, "#707b85"),'
    elif stripped.startswith('("') and "STOCK HISTORY" in line:
        lines[i] = '            ("STOCK HISTORY", "Review inventory movements", self.history, "#667887"),'
    elif stripped.startswith('("') and "REPORTS / BACKUP" in line:
        lines[i] = '            ("REPORTS / BACKUP", "Reports and database backup", self.reports, "#64747f"),'
    elif stripped.startswith('("') and "SETTINGS" in line:
        lines[i] = '            ("SETTINGS", "Company and system settings", self.settings, "#737b82"),'
    elif "tile_options.append((" in line and "ADMIN CONTROL" in line:
        lines[i] = '            tile_options.append(("ADMIN CONTROL", "Manage permissions and controls", self.control, "#777b80"))'
    elif "tk.Button(nav_inner, text=" in line and "ADMIN CONTROL" in line:
        lines[i] = line.replace(line.split("text=", 1)[1].split(",", 1)[0], '"ADMIN CONTROL"')
    elif "tk.Button(sidebar, text=" in line and "LOG OUT" in line:
        lines[i] = line.replace(line.split("text=", 1)[1].split(",", 1)[0], '"LOG OUT"')

path.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("Dashboard cleanup script completed.")