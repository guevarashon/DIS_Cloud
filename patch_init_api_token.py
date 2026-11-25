from pathlib import Path

path = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
source = path.read_text(encoding="utf-8")

old = '''        self.editing_part_id = None
        self.current_username = None
'''

new = '''        self.editing_part_id = None
        self.api_token = None
        self.current_username = None
'''

if source.count(old) != 1:
    raise SystemExit("Patch stopped: expected initialization block was not found exactly once.")

source = source.replace(old, new, 1)
path.write_text(source, encoding="utf-8")

print("API token initialization added.")