from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

start_marker = '        ttk.Label(body, text="Released Items"'
end_marker = '        ttk.Button(win, text="Print Release Slip"'

start = s.find(start_marker, s.find("    def view_sale_details(self):"))
if start < 0:
    raise SystemExit("Start marker not found. No changes made.")

end = s.find(end_marker, start)
if end < 0:
    raise SystemExit("End marker not found. No changes made.")

replacement = '''        ttk.Label(body, text="Released Items", font=("Arial", 11, "bold")).pack(anchor="w", pady=(6, 2))
        grand_total = sum(float(r[4] or 0) for r in rows)
        ttk.Label(
            body,
            text=f"GRAND TOTAL: PHP {grand_total:,.2f}",
            font=("Arial", 12, "bold")
        ).pack(anchor="e", pady=(2, 8))

        tree = self.make_tree(body, ("code", "name", "qty", "price", "total"), ("Part Code", "Part Name", "Quantity", "Unit Price", "Line Total"))
        for row in rows:
            tree.insert("", "end", values=(row[0], row[1], row[2], f"PHP {float(row[3] or 0):,.2f}", f"PHP {float(row[4] or 0):,.2f}"))
'''

s = s[:start] + replacement + s[end:]
p.write_text(s, encoding="utf-8")
print("Sales details total moved above the expanding items table.")
