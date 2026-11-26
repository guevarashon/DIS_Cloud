from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Backend\main.py")
s = p.read_text(encoding="utf-8")

start = s.index('@app.get("/orders/customers")')
end = s.index('@app.get("/customers")', start)
block = s[start:end].strip() + "\n\n\n"

s = s[:start] + s[end:]
insert = s.index('@app.get("/orders/{po}")')
s = s[:insert] + block + s[insert:]

p.write_text(s, encoding="utf-8")
print("SUCCESS: Customer endpoint moved above the P.O. detail route.")
