from pathlib import Path

source = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")

text = source.read_text(encoding="utf-8")

start_marker = "    def refresh_parts(self):"
end_marker = "    def delete_part(self):"

if text.count(start_marker) != 1:
    raise SystemExit("STOP: Could not uniquely locate refresh_parts().")

start = text.index(start_marker)
end = text.index(end_marker, start)

new_function = '''    def refresh_parts(self):
        if not hasattr(self, "part_tree"):
            return

        self.clear_tree(self.part_tree)
        term = self.part_search.get().strip() if hasattr(self, "part_search") else ""

        try:
            path = "/inventory"
            if term:
                path += "?" + urllib.parse.urlencode({"search": term})

            result = api_request(
                path,
                token=self.api_token
            )

            rows = result.get("inventory", [])

            for part in rows:
                purchase_cost = float(part.get("cost") or 0)
                sales_price = float(part.get("selling_price") or 0)

                self.part_tree.insert(
                    "",
                    "end",
                    values=(
                        part["id"],
                        part.get("code", ""),
                        part.get("name", ""),
                        part.get("stock", 0),
                        part.get("unit", ""),
                        f"{purchase_cost:,.2f}",
                        f"{sales_price:,.2f}"
                    )
                )

        except Exception as err:
            messagebox.showerror(
                "Inventory Error",
                str(err),
                parent=self.root
            )
'''

updated = text[:start] + new_function + text[end:]

source.write_text(updated, encoding="utf-8")

print("SUCCESS: refresh_parts() migrated to the DIS API.")