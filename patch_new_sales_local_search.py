from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

anchor = '        sale_name_values = [f"{name} | {code}" for code, name in parts]\n'
if s.count(anchor) != 1:
    raise SystemExit("STOP: Could not uniquely locate the New Sales parts list.")

s = s.replace(
    anchor,
    anchor + '        self._sale_parts_cache = [{"code": str(code or ""), "name": str(name or "")} for code, name in parts]\n',
    1
)

start = s.find("    def sale_part_search(self, event=None):")
end = s.find("    def fill_customer_order_price(self, event=None):", start)

if start < 0 or end < 0:
    raise SystemExit("STOP: Could not locate the New Sales search functions.")

new_methods = '''    def sale_part_search(self, event=None):
        widget = getattr(event, "widget", None) if event is not None else None
        item = self._sale_item_for_widget(widget)
        if not item:
            return

        is_name_field = widget is item.get("part_name")
        raw = widget.get().strip()
        term = raw.split(" | ", 1)[0].strip()

        old = getattr(widget, "_sale_search_after_id", None)
        if old:
            try:
                widget.after_cancel(old)
            except tk.TclError:
                pass

        if not term:
            widget.configure(values=[])
            widget._sale_search_rows = []
            popup = getattr(widget, "_autocomplete_popup", None)
            if popup and popup.winfo_exists():
                popup.withdraw()
            self.set_entry_text(item.get("price"), "")
            return

        widget._sale_search_after_id = widget.after(
            120,
            lambda w=widget, t=term, n=is_name_field:
                self._perform_sale_part_search(w, t, n)
        )

    def _perform_sale_part_search(self, widget, term, is_name_field):
        try:
            if not widget.winfo_exists():
                return

            current = widget.get().strip().split(" | ", 1)[0].strip()
            if current.casefold() != term.casefold():
                return

            rows = [
                part for part in getattr(self, "_sale_parts_cache", [])
                if term.casefold() in part.get("code", "").casefold()
                or term.casefold() in part.get("name", "").casefold()
            ][:30]

            widget._sale_search_rows = rows
            widget._sale_search_term = term.casefold()

            if is_name_field:
                values = [
                    f"{part['name']} | {part['code']}" for part in rows
                ]
            else:
                values = [
                    f"{part['code']} | {part['name']}" for part in rows
                ]

            widget.configure(values=values)
            self.auto_post_combobox(widget)

        except (RuntimeError, KeyError, TypeError, tk.TclError) as err:
            messagebox.showerror("Sales Part Search Error", str(err))

    def fill_sale_price(self, event=None):
        widget = getattr(event, "widget", None) if event is not None else None
        item = self._sale_item_for_widget(widget)
        if not item:
            return

        old = getattr(widget, "_sale_search_after_id", None)
        if old:
            try:
                widget.after_cancel(old)
            except tk.TclError:
                pass

        part_widget = item["part"]
        name_widget = item["part_name"]
        is_name_field = widget is name_widget
        value = widget.get().strip().split(" | ", 1)[0].strip()
        part = None

        if value:
            field = "name" if is_name_field else "code"
            other = "code" if is_name_field else "name"

            part = next(
                (
                    row for row in getattr(self, "_sale_parts_cache", [])
                    if row.get(field, "").casefold() == value.casefold()
                    or row.get(other, "").casefold() == value.casefold()
                ),
                None
            )

        if part:
            code = part.get("code", "")
            name = part.get("name", "")
            self.set_editable_entry_text(part_widget, code)
            self.set_editable_entry_text(name_widget, name)

            if item.get("_sale_priced_code") != code or not item["price"].get():
                pricing = self.get_part_pricing(code)
                self.set_entry_text(
                    item["price"],
                    f"{pricing[2]:.2f}" if pricing else ""
                )
            item["_sale_priced_code"] = code
        else:
            other_widget = part_widget if is_name_field else name_widget
            self.set_editable_entry_text(other_widget, "")
            self.set_entry_text(item["price"], "")
            item["_sale_priced_code"] = ""

'''
s = s[:start] + new_methods + s[end:]
p.write_text(s, encoding="utf-8")
print("New Sales local-search patch applied.")
