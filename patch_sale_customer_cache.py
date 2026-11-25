from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

start = s.index("    def _perform_sale_customer_search(self, widget, term, by_name=False):")
end = s.index("    def build_customer_orders(self):", start)

new = '''    def _perform_sale_customer_search(self, widget, term, by_name=False):
        try:
            if not widget.winfo_exists() or widget.get().strip() != term:
                return
        except tk.TclError:
            return

        query = urllib.parse.urlencode({"search": term})

        def work():
            return api_request(
                f"/sales/customers?{query}",
                token=self.api_token
            ).get("customers", [])

        def done(result):
            if isinstance(result, Exception):
                return
            try:
                if not widget.winfo_exists() or widget.get().strip() != term:
                    return

                self._sale_customer_cache = getattr(
                    self, "_sale_customer_cache", {}
                )
                for row in result:
                    code = (row.get("customer_code") or "").casefold()
                    name = (row.get("customer_name") or "").casefold()
                    if code:
                        self._sale_customer_cache[("code", code)] = row
                    if name:
                        self._sale_customer_cache[("name", name)] = row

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
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip()
            )

    def customer_code_lookup(self, event=None):
        widget = self.sale_fields.get("code")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip()
            )

    def customer_name_search(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self._schedule_sale_customer_search(widget, by_name=True)

    def customer_name_selected(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip(),
                by_name=True
            )

    def customer_name_lookup(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip(),
                by_name=True
            )

    def fill_customer_release_fields(self, value, by_name=False):
        if not value:
            return

        expected = value.strip()
        cache = getattr(self, "_sale_customer_cache", {})
        row = cache.get((
            "name" if by_name else "code",
            expected.casefold()
        ))

        if row:
            fields = {
                "code": "customer_code",
                "customer": "customer_name",
                "address": "address",
                "contact": "contact_number"
            }
            for key, field_name in fields.items():
                entry = self.sale_fields.get(key)
                if entry:
                    entry.delete(0, "end")
                    entry.insert(0, row.get(field_name) or "")
            return

        source_key = "customer" if by_name else "code"
        source_widget = self.sale_fields.get(source_key)
        query = urllib.parse.urlencode({
            "search": expected,
            "exact": "true",
            "by_name": "true" if by_name else "false"
        })

        def work():
            result = api_request(
                f"/sales/customers?{query}",
                token=self.api_token
            )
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

                if row:
                    cache_key = (
                        "name" if by_name else "code",
                        expected.casefold()
                    )
                    self._sale_customer_cache = getattr(
                        self, "_sale_customer_cache", {}
                    )
                    self._sale_customer_cache[cache_key] = row

                fields = {
                    "code": "customer_code",
                    "customer": "customer_name",
                    "address": "address",
                    "contact": "contact_number"
                }
                for key, field_name in fields.items():
                    entry = self.sale_fields.get(key)
                    if entry:
                        entry.delete(0, "end")
                        if row:
                            entry.insert(0, row.get(field_name) or "")
            except tk.TclError:
                return

        self._run_sale_async(work, done)

'''
p.write_text(s[:start] + new + s[end:], encoding="utf-8")
print("New Sales customer cache patch applied.")
