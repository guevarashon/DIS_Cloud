from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

old = "self.refresh_orders(); self.refresh_home(); self._po_window_refresh()"
new = "self.refresh_orders(); self.refresh_home()"

if s.count(old) != 1:
    print("STOP: Expected code was not found exactly once. No changes made.")
else:
    s = s.replace(old, new, 1)
    p.write_text(s, encoding="utf-8")
    print("SUCCESS: Removed duplicate P.O. table refresh.")
