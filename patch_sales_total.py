from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

old1 = '        self.sales_tree.bind("<Double-1>",lambda e:self.view_sale_details())'
new1 = '''        self.sales_total_label = ttk.Label(
            self.sales,
            text="TOTAL PURCHASED: PHP 0.00",
            font=("Arial", 11, "bold"),
            anchor="e"
        )
        self.sales_total_label.pack(fill="x", padx=10, pady=(0, 8))
        self.sales_tree.bind("<Double-1>",lambda e:self.view_sale_details())'''

old2 = '''            rows = result.get("sales", [])

            for row in rows:'''
new2 = '''            rows = result.get("sales", [])
            total_purchase = 0.0

            for row in rows:
                try:
                    total_purchase += float(str(row.get("total") or 0).replace(",", ""))
                except (ValueError, TypeError):
                    pass'''

old3 = '''                self.sales_tree.insert("", "end", values=display)

        except (RuntimeError, ValueError, TypeError) as e:'''
new3 = '''                self.sales_tree.insert("", "end", values=display)

            if hasattr(self, "sales_total_label"):
                self.sales_total_label.configure(
                    text=f"TOTAL PURCHASED: PHP {total_purchase:,.2f}"
                )

        except (RuntimeError, ValueError, TypeError) as e:'''

for old, new, name in (
    (old1, new1, "Sales total label"),
    (old2, new2, "Sales total calculation"),
    (old3, new3, "Sales total display"),
):
    count = s.count(old)
    if count != 1:
        raise SystemExit(f"STOP: {name} expected once, found {count}. No changes saved.")
    s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("Sales View total added successfully.")
