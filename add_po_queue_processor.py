from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

marker = "    def customer_code_search(self, event=None):"

method = '''    def _process_po_async_queue(self):
        try:
            while True:
                callback, result = self._po_async_queue.get_nowait()
                try:
                    callback(result)
                except Exception as err:
                    messagebox.showerror("Purchase Order", str(err))
        except queue.Empty:
            pass

        try:
            if self.root.winfo_exists():
                self.root.after(50, self._process_po_async_queue)
        except tk.TclError:
            pass

'''

if s.count(marker) != 1:
    print("STOP: Insertion point not found exactly once. No changes made.")
elif "def _process_po_async_queue(self):" in s:
    print("STOP: P.O. queue processor already exists. No changes made.")
else:
    p.write_text(s.replace(marker, method + marker, 1), encoding="utf-8")
    print("SUCCESS: P.O. queue processor added.")
