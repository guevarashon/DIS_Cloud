from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

old1 = '''                    receipt_cur = c.execute("INSERT INTO receipts (order_id,qty,received_date,unit_cost,invoice_number) VALUES (%s,%s,%s,%s,%s) RETURNING id", (oid,qty,date.today().isoformat(),unit_cost or 0,invoice_number))
                    self.last_receipt_id = receipt_cur.fetchone()[0]
'''
new1 = '''                    receipt_cur = c.execute("INSERT INTO receipts (order_id,qty,received_date,unit_cost,invoice_number) VALUES (%s,%s,%s,%s,%s) RETURNING id", (oid,qty,date.today().isoformat(),unit_cost or 0,invoice_number))
                    self.last_receipt_id = receipt_cur.fetchone()[0]
'''
old_move1 = '''                    c.execute("INSERT INTO stock_movements (part_id,movement_type,quantity,reference,notes,movement_date,username) VALUES (%s,%s,%s,%s,%s,%s,%s)",(pid,"STOCK IN",qty,f"PO {po}","Purchase order receiving",date.today().isoformat(),self.current_username or ""))
'''
new_move1 = '''                    movement_cur = c.execute("INSERT INTO stock_movements (part_id,movement_type,quantity,reference,notes,movement_date,username,receipt_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",(pid,"STOCK IN",qty,f"PO {po}","Purchase order receiving",date.today().isoformat(),self.current_username or "",self.last_receipt_id))
                    movement_cur.fetchone()
'''
old2 = '''                cur=c.execute("INSERT INTO receipts (order_id,qty,received_date,unit_cost) VALUES (%s,%s,%s,%s) RETURNING id",(oid,qty,date.today().isoformat(),unit_cost or 0))
                self.last_receipt_id=cur.fetchone()[0]
'''
new2 = '''                cur=c.execute("INSERT INTO receipts (order_id,qty,received_date,unit_cost) VALUES (%s,%s,%s,%s) RETURNING id",(oid,qty,date.today().isoformat(),unit_cost or 0))
                self.last_receipt_id=cur.fetchone()[0]
'''
old_move2 = '''                c.execute("INSERT INTO stock_movements (part_id,movement_type,quantity,reference,notes,movement_date,username) VALUES (%s,%s,%s,%s,%s,%s,%s)",(pid,"STOCK IN",qty,f"PO {po}","Purchase order receiving",date.today().isoformat(),self.current_username or ""))
'''
new_move2 = '''                movement_cur=c.execute("INSERT INTO stock_movements (part_id,movement_type,quantity,reference,notes,movement_date,username,receipt_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",(pid,"STOCK IN",qty,f"PO {po}","Purchase order receiving",date.today().isoformat(),self.current_username or "",self.last_receipt_id))
                movement_cur.fetchone()
'''

for old, new, label in [
    (old1, new1, "multi-item receipt insert"),
    (old_move1, new_move1, "multi-item stock movement"),
    (old2, new2, "single-item receipt insert"),
    (old_move2, new_move2, "single-item stock movement"),
]:
    if old not in s:
        raise SystemExit("STOP: Could not find expected code for " + label)
    s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("SUCCESS: Both receiving paths now save the receipt_id on stock movements.")
