from pathlib import Path
import re

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

def replace_method(source, name, replacement):
    pattern = rf"^    def {name}\(.*?(?=^    def |\Z)"
    updated, count = re.subn(
        pattern, lambda m: replacement.rstrip() + "\n\n",
        source, count=1, flags=re.M | re.S
    )
    if count != 1:
        raise RuntimeError(f"Could not safely locate method: {name}")
    return updated

s = replace_method(s, "sale_part_search", '''
    def sale_part_search(self, event=None):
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
            self.set_entry_text(item.get("price"), "")
            return

        widget._sale_search_after_id = widget.after(
            350,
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

            query = urllib.parse.urlencode({"search": term})
            result = api_request(
                f"/sales/parts?{query}",
                token=self.api_token
            )
            rows = result.get("parts", [])

            if not widget.winfo_exists():
                return
            widget._sale_search_rows = rows
            widget._sale_search_term = term.casefold()

            if is_name_field:
                values = [
                    f"{part.get('name', '')} | {part.get('code', '')}"
                    for part in rows
                ]
            else:
                values = [
                    f"{part.get('code', '')} | {part.get('name', '')}"
                    for part in rows
                ]

            widget.configure(values=values)
            self.auto_post_combobox(widget)

        except (RuntimeError, KeyError, TypeError, tk.TclError) as err:
            messagebox.showerror("Sales Part Search Error", str(err))
''')

s = replace_method(s, "fill_sale_price", '''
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
            cached = getattr(widget, "_sale_search_rows", [])
            for row in cached:
                field = "name" if is_name_field else "code"
                other = "code" if is_name_field else "name"
                if (
                    str(row.get(field, "")).casefold() == value.casefold()
                    or str(row.get(other, "")).casefold() == value.casefold()
                ):
                    part = row
                    break

            if part is None:
                try:
                    query = urllib.parse.urlencode({"search": value})
                    result = api_request(
                        f"/sales/parts?{query}",
                        token=self.api_token
                    )
                    parts = result.get("parts", [])
                    part = next(
                        (
                            row for row in parts
                            if str(row.get("code", "")).casefold() == value.casefold()
                            or str(row.get("name", "")).casefold() == value.casefold()
                        ),
                        None
                    )
                except (RuntimeError, KeyError, TypeError) as err:
                    messagebox.showerror("Sales Part Search Error", str(err))
                    return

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
''')

s = replace_method(s, "customer_code_search", '''
    def customer_code_search(self, event=None):
        widget = self.sale_fields.get("code")
        if widget:
            self._schedule_sale_customer_search(widget, by_name=False)

    def _schedule_sale_customer_search(self, widget, by_name=False):
        old = getattr(widget, "_sale_customer_search_after_id", None)
        if old:
            try:
                widget.after_cancel(old)
            except tk.TclError:
                pass

        term = widget.get().strip()
        if not term:
            widget.configure(values=[])
            return

        widget._sale_customer_search_after_id = widget.after(
            350,
            lambda w=widget, t=term, n=by_name:
                self._perform_sale_customer_search(w, t, n)
        )

    def _perform_sale_customer_search(self, widget, term, by_name=False):
        try:
            if not widget.winfo_exists() or widget.get().strip() != term:
                return

            query = urllib.parse.urlencode({"search": term})
            result = api_request(
                f"/sales/customers?{query}",
                token=self.api_token
            )
            rows = result.get("customers", [])

            if not widget.winfo_exists() or widget.get().strip() != term:
                return

            if by_name:
                values = [
                    f"{row.get('customer_name', '')} | {row.get('customer_code', '')}"
                    for row in rows
                ]
            else:
                values = [
                    f"{row.get('customer_code', '')} | {row.get('customer_name', '')}"
                    for row in rows
                ]

            widget.configure(values=values)
            self.auto_post_combobox(widget)

        except (RuntimeError, ValueError, TypeError, tk.TclError) as err:
            messagebox.showerror("Customer Search", str(err))
''')

s = replace_method(s, "customer_name_search", '''
    def customer_name_search(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self._schedule_sale_customer_search(widget, by_name=True)
''')

old = '''        self.sale_items_container = ttk.Frame(items_frame)
        self.sale_items_container.pack(fill="both", expand=True)

        def add_item_row(initial=None):
'''
new = '''        self.sale_items_container = ttk.Frame(items_frame)
        self.sale_items_container.pack(fill="both", expand=True)

        with connect() as c:
            parts = c.execute(
                "SELECT code,name FROM parts ORDER BY code"
            ).fetchall()
        sale_code_values = [f"{code} | {name}" for code, name in parts]
        sale_name_values = [f"{name} | {code}" for code, name in parts]

        def add_item_row(initial=None):
'''
if old not in s:
    raise RuntimeError("Could not find the New Sales item-row setup")
s = s.replace(old, new, 1)

old = '''            item = {}
            with connect() as c:
                parts = c.execute("SELECT code,name FROM parts ORDER BY code").fetchall()
            code_entry = ttk.Combobox(row_frame, width=22, values=[f"{code} | {name}" for code, name in parts])
            name_entry = ttk.Combobox(row_frame, width=34, values=[f"{name} | {code}" for code, name in parts])
'''
new = '''            item = {}
            code_entry = ttk.Combobox(row_frame, width=22, values=sale_code_values)
            name_entry = ttk.Combobox(row_frame, width=34, values=sale_name_values)
'''
if old not in s:
    raise RuntimeError("Could not find the repeated parts query inside add_item_row")
s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("New Sales lag patch applied.")
print("Only New Sales search and item-row code was changed.")
