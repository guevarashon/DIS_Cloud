from pathlib import Path
p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")
old = '        ("receiving", "Parts Received"),'
new = '        ("receiving", "Parts Received"),\n        ("manage_receipts", "Edit and Delete Receiving Records"),'
if s.count(old) != 1:
    raise SystemExit("STOP: Expected permission line was not found exactly once.")
p.write_text(s.replace(old, new, 1), encoding="utf-8")
print("SUCCESS: Receipt management permission added.")
