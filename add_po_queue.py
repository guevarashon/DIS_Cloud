from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

old = '        self._sale_async_queue = queue.Queue()\n        self.root.after(50, self._process_sale_async_queue)'
new = ('        self._sale_async_queue = queue.Queue()\n'
       '        self._po_async_queue = queue.Queue()\n'
       '        self.root.after(50, self._process_sale_async_queue)\n'
       '        self.root.after(50, self._process_po_async_queue)')

if s.count(old) != 1:
    print("STOP: Initialization code was not found exactly once. No changes made.")
else:
    p.write_text(s.replace(old, new, 1), encoding="utf-8")
    print("SUCCESS: P.O. background queue initialized.")
