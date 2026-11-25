from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

start = s.index("    def refresh_home(self):")
end = s.index("    def build_inventory(self):", start)

new = '''    def refresh_home(self):
        box = self.home_box
        self._home_refresh_id = getattr(self, "_home_refresh_id", 0) + 1
        refresh_id = self._home_refresh_id

        if not box.winfo_exists():
            return

        for widget in box.winfo_children():
            widget.destroy()

        ttk.Label(box, text="Loading dashboard summary...").pack(
            side="left", padx=10, pady=12
        )

        def update_summary(result):
            if refresh_id != self._home_refresh_id:
                return
            if not box.winfo_exists():
                return

            for widget in box.winfo_children():
                widget.destroy()

            if isinstance(result, Exception):
                ttk.Label(
                    box, text="Dashboard summary unavailable"
                ).pack(side="left", padx=10, pady=12)
                return

            for label, value in [
                ("Total Parts", result["total_parts"]),
                ("Open Orders", result["open_orders"]),
                ("Low Stock Items", result["low_stock"]),
                ("Units Received Today", result["received_today"])
            ]:
                card = ttk.LabelFrame(box, text=label, padding=18)
                card.pack(
                    side="left", fill="both",
                    expand=True, padx=5
                )
                ttk.Label(
                    card, text=str(value),
                    font=("Arial", 23, "bold")
                ).pack()

        self._run_sale_async(
            lambda: api_request(
                "/dashboard/summary",
                token=self.api_token
            ),
            update_summary
        )

'''
p.write_text(s[:start] + new + s[end:], encoding="utf-8")
print("Dashboard refresh updated.")
