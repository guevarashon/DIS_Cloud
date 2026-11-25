from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

start = s.index("    def print_last_receipt(self):")
end = s.index("    def view_receiving_po_details(self):", start)

new = '''    def print_last_receipt(self):
        if not self.last_receipt_id:
            messagebox.showwarning("No Receipt", "Record a receipt first in this session.")
            return

        try:
            with connect() as c:
                current = c.execute(
                    """SELECT r.id, o.po, COALESCE(r.invoice_number, ''),
                              r.received_date, COALESCE(o.supplier, '')
                       FROM receipts r
                       JOIN orders o ON o.id = r.order_id
                       WHERE r.id = %s""",
                    (self.last_receipt_id,)
                ).fetchone()

                if not current:
                    messagebox.showerror("Receipt Not Found", "The receipt record could not be found.")
                    return

                receipt_id, po, invoice, received_date, supplier = current

                rows = c.execute(
                    """SELECT p.code, p.name, r.qty, COALESCE(r.unit_cost, 0)
                       FROM receipts r
                       JOIN orders o ON o.id = r.order_id
                       JOIN parts p ON p.id = o.part_id
                       WHERE o.po = %s
                         AND COALESCE(r.invoice_number, '') = %s
                         AND r.received_date = %s
                       ORDER BY r.id""",
                    (po, invoice, received_date)
                ).fetchall()

            vat_rate = float(self.get_setting("vat_percent", "12") or 0)
            factor = 1 + vat_rate / 100.0

            table_rows = []
            total_ex = 0.0
            total_vat = 0.0
            total_inc = 0.0

            for code, name, qty, unit_inc in rows:
                qty = int(qty or 0)
                unit_inc = float(unit_inc or 0)
                unit_ex = unit_inc / factor if factor else unit_inc
                unit_vat = unit_inc - unit_ex

                line_inc = qty * unit_inc
                line_ex = qty * unit_ex
                line_vat = qty * unit_vat

                total_inc += line_inc
                total_ex += line_ex
                total_vat += line_vat

                table_rows.append((
                    code,
                    name,
                    qty,
                    f"PHP {unit_ex:,.2f}",
                    f"PHP {unit_vat:,.2f}",
                    f"PHP {unit_inc:,.2f}",
                    f"PHP {line_ex:,.2f}",
                    f"PHP {line_vat:,.2f}",
                    f"PHP {line_inc:,.2f}"
                ))

            keys = (
                "Receipt ID", "P.O. Number", "Invoice Number",
                "Supplier", "Received Date", "VAT Rate"
            )
            details = (
                receipt_id, po, invoice or "-", supplier or "-",
                received_date, f"{vat_rate:g}%"
            )
            headers = (
                "Part Code", "Part Name", "Qty Received",
                "Unit Price Ex VAT", "Unit VAT", "Unit Price Inc VAT",
                "Total Ex VAT", "Total VAT", "Total Inc VAT"
            )
            summary = (
                ("TOTAL WITHOUT VAT", f"PHP {total_ex:,.2f}"),
                ("TOTAL VAT", f"PHP {total_vat:,.2f}"),
                ("TOTAL WITH VAT", f"PHP {total_inc:,.2f}")
            )

            self._open_printable_html(
                "Parts Receiving Receipt",
                list(zip(keys, details)),
                table_rows=table_rows,
                table_headers=headers,
                summary_rows=summary
            )

        except (ValueError, TypeError, psycopg.Error) as e:
            messagebox.showerror("Print Receipt", str(e))

'''
if s.count("    def print_last_receipt(self):") != 1:
    raise SystemExit("Expected exactly one print function; no changes made.")

p.with_name("repair_receiving_print.py").write_text(
    "from pathlib import Path\n"
    "p = Path(r'C:\\Users\\gueva\\Desktop\\DIS_Cloud\\DIS_Neon.py')\n"
    "s = p.read_text(encoding='utf-8')\n"
    "start = s.index('    def print_last_receipt(self):')\n"
    "end = s.index('    def view_receiving_po_details(self):', start)\n"
    "new = " + repr(new) + "\n"
    "p.write_text(s[:start] + new + s[end:], encoding='utf-8')\n"
    "print('Receiving print function replaced.')\n",
    encoding="utf-8"
)
print("Repair script created. DIS_Neon.py has not been changed.")
