from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

old = '''        company_name = self.get_setting("company_name", "").strip() or "DIS - DETAILED INFORMATION SYSTEM"
        company_lines = "<br>".join(html.escape(self.get_setting(key, "").strip()) for key in ("company_address", "company_phone", "company_details") if self.get_setting(key, "").strip())
'''

new = '''        with connect() as c:
            settings_rows = c.execute(
                "SELECT setting_key, setting_value FROM app_settings WHERE setting_key IN (%s, %s, %s, %s)",
                ("company_name", "company_address", "company_phone", "company_details")
            ).fetchall()
        company_settings = {row[0]: (row[1] or "").strip() for row in settings_rows}
        company_name = company_settings.get("company_name", "") or "DIS - DETAILED INFORMATION SYSTEM"
        company_lines = "<br>".join(
            html.escape(company_settings.get(key, ""))
            for key in ("company_address", "company_phone", "company_details")
            if company_settings.get(key, "")
        )
'''

if s.count(old) != 1:
    raise SystemExit(f"Stopped safely: expected one matching section, found {s.count(old)}.")

p.write_text(s.replace(old, new, 1), encoding="utf-8")
print("Print settings lookup optimized: one database query instead of seven.")
