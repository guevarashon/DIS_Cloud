from pathlib import Path
import re

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

assert "import queue" not in s
s = s.replace("import tempfile\n", "import tempfile\nimport queue\nimport threading\n", 1)

old = "        self.root = root\n"
new = (
    "        self.root = root\n"
    "        self._sale_async_queue = queue.Queue()\n"
    "        self.root.after(50, self._process_sale_async_queue)\n"
)
assert old in s
s = s.replace(old, new, 1)

start = s.index("    def fill_sale_price(self, event=None):")
end = s.index("    def fill_customer_order_price", start)

price_code = '''    def fill_sale_price(self, event=None):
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

        part = next(
            (
                row for row in getattr(self, "_sale_parts_cache", [])
                if row.get("name" if is_name_field else "code", "").casefold() == value.casefold()
                or row.get("code" if is_name_field else "name", "").casefold() == value.casefold()
            ),
            None
        ) if value else None

        if not part:
            other_widget = part_widget if is_name_field else name_widget
            self.set_editable_entry_text(other_widget, "")
            self.set_entry_text(item["price"], "")
            item["_sale_priced_code"] = ""
            return

        code = part.get("code", "")
        self.set_editable_entry_text(part_widget, code)
        self.set_editable_entry_text(name_widget, part.get("name", ""))

        if item.get("_sale_priced_code") == code and item["price"].get():
            return

        item["_sale_priced_code"] = code
        self.set_entry_text(item["price"], "")

        def load_price():
            query = urllib.parse.urlencode({"search": code.strip()})
            result = api_request(f"/inventory?{query}", token=self.api_token)
            row = next(
                (r for r in result.get("inventory", [])
                 if str(r.get("code", "")).strip().casefold() == code.strip().casefold()),
                None
            )
            return round(float(row.get("selling_price") or 0), 2) if row else None

        def apply_price(result):
            if isinstance(result, Exception):
                messagebox.showerror("Part Pricing Error", str(result))
                return
            try:
                if not part_widget.winfo_exists() or not item["price"].winfo_exists():
                    return
                current = part_widget.get().strip().split(" | ", 1)[0].strip()
                if current.casefold() == code.casefold() and item.get("_sale_priced_code") == code:
                    self.set_entry_text(item["price"], f"{result:.2f}" if result is not None else "")
            except tk.TclError:
                return

        self._run_sale_async(load_price, apply_price)

'''
s = s[:start] + price_code + s[end:]

start = s.index("    def customer_code_search(self, event=None):")
lookup_start = s.index("    def fill_customer_release_fields(self, value, by_name=False):", start)
next_method = re.search(r"\n    def [A-Za-z_]\w*\(", s[lookup_start + 10:])
assert next_method, "Could not locate the method after customer lookup."
end = lookup_start + 10 + next_method.start()

customer_code = '''    def _run_sale_async(self, work, callback):
        def worker():
            try:
                result = work()
            except Exception as err:
                result = err
            self._sale_async_queue.put((callback, result))

        threading.Thread(target=worker, daemon=True).start()

    def _process_sale_async_queue(self):
        try:
            while True:
                callback, result = self._sale_async_queue.get_nowait()
                try:
                    callback(result)
                except Exception as err:
                    messagebox.showerror("New Sales", str(err))
        except queue.Empty:
            pass

        try:
            if self.root.winfo_exists():
                self.root.after(50, self._process_sale_async_queue)
        except tk.TclError:
            pass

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
        except tk.TclError:
            return

        query = urllib.parse.urlencode({"search": term})

        def work():
            return api_request(f"/sales/customers?{query}", token=self.api_token).get("customers", [])

        def done(result):
            if isinstance(result, Exception):
                messagebox.showerror("Customer Search", str(result))
                return
            try:
                if not widget.winfo_exists() or widget.get().strip() != term:
                    return
                if by_name:
                    values = [
                        f"{row.get('customer_name', '')} | {row.get('customer_code', '')}"
                        for row in result
                    ]
                else:
                    values = [
                        f"{row.get('customer_code', '')} | {row.get('customer_name', '')}"
                        for row in result
                    ]
                widget.configure(values=values)
                self.auto_post_combobox(widget)
            except tk.TclError:
                return

        self._run_sale_async(work, done)

    def customer_selected(self, event=None):
        widget = self.sale_fields.get("code")
        if widget:
            self.fill_customer_release_fields(widget.get().strip().split(" | ", 1)[0].strip())

    def customer_code_lookup(self, event=None):
        widget = self.sale_fields.get("code")
        if widget:
            self.fill_customer_release_fields(widget.get().strip().split(" | ", 1)[0].strip())

    def customer_name_search(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self._schedule_sale_customer_search(widget, by_name=True)

    def customer_name_selected(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip(), by_name=True
            )

    def customer_name_lookup(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip(), by_name=True
            )

    def fill_customer_release_fields(self, value, by_name=False):
        if not value:
            return

        source_key = "customer" if by_name else "code"
        source_widget = self.sale_fields.get(source_key)
        expected = value.strip()

        query = urllib.parse.urlencode({
            "search": expected,
            "exact": "true",
            "by_name": "true" if by_name else "false"
        })

        def work():
            result = api_request(f"/sales/customers?{query}", token=self.api_token)
            rows = result.get("customers", [])
            return rows[0] if rows else None

        def done(row):
            if isinstance(row, Exception):
                messagebox.showerror("Customer Lookup", str(row))
                return
            try:
                if source_widget and source_widget.winfo_exists():
                    current = source_widget.get().strip().split(" | ", 1)[0].strip()
                    if current.casefold() != expected.casefold():
                        return

                fields = {
                    "code": "customer_code",
                    "customer": "customer_name",
                    "address": "address",
                    "contact": "contact_number"
                }
                for key, field_name in fields.items():
                    entry = self.sale_fields[key]
                    entry.delete(0, "end")
                    if row:
                        entry.insert(0, row.get(field_name) or "")
            except tk.TclError:
                return

        self._run_sale_async(work, done)

'''
s = s[:start] + customer_code + s[end:]

p.write_text(s, encoding="utf-8")
print("New Sales asynchronous fix applied.")
