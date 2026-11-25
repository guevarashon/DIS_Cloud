import sys
from pathlib import Path

backend = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Backend")
sys.path.insert(0, str(backend))

from database import get_connection

with get_connection() as conn:
    remaining = conn.execute("""
        SELECT id, part_id, quantity
        FROM sales
        WHERE COALESCE(NULLIF(sale_group, 0), id) = 9
    """).fetchall()

    print("SALE #9:")
    print("RECORDS REMAINING:", len(remaining))
    if remaining:
        print(remaining)
    else:
        print("Sale #9 successfully removed.")

    print("\nCURRENT STOCK:")
    stocks = conn.execute("""
        SELECT code, name, stock
        FROM parts
        WHERE code IN ('3', '1')
        ORDER BY code DESC
    """).fetchall()

    for code, name, stock in stocks:
        print(f"{code} | {name} | Stock: {stock}")

    print("\nSALE REVERSAL MOVEMENTS:")
    movements = conn.execute("""
        SELECT p.code, p.name, sm.movement_type,
               sm.quantity, sm.reference
        FROM stock_movements sm
        JOIN parts p ON p.id = sm.part_id
        WHERE sm.reference = 'SALE DELETE 9'
        ORDER BY p.code
    """).fetchall()

    if movements:
        for row in movements:
            print(" | ".join(str(value) for value in row))
    else:
        print("No reversal movements found.")
