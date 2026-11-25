
from pathlib import Path

path = Path("DIS_Neon.py")
text = path.read_text(encoding="utf-8")

replacements = {
    "Ã¢â€šÂ±": "PHP ",
    "Ã¢â‚¬â€": "-",
    "Ã¢â‚¬Â¢": "|",
    "Ã¢Ë†â€™": "-",
}

for old, new in replacements.items():
    count = text.count(old)
    text = text.replace(old, new)
    print(f"Replaced {count} occurrence(s): {old!r}")

path.write_text(text, encoding="utf-8")
print("Text symbol cleanup completed.")
