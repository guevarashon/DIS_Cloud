import sys
from pathlib import Path

backend = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Backend")
sys.path.insert(0, str(backend))

from database import get_connection

with get_connection() as conn:
    latest = conn.execute("""
        SELECT COALESCE(NULLIF(sale_group, 0), id) AS group_id,
               MIN(id) AS first_id,
               MAX(release_date) AS release_date,
               MIN(customer_name) AS customer
        FROM sales
        GROUP BY COALESCE(NULLIF(sale_group, 0), id)
        ORDER BY MIN(id) DESC
        LIMIT 1
    """).fetchone()

    if not latest:
        print("No saved sales found.")
    else:
        group_id, first_id, release_date, customer = latest
        print(f"Latest sale group: {group_id}")
        print(f"Release date: {release_date}")
        print(f"Customer: {customer}")
        print("\nITEMS AND CURRENT STOCK:")

        rows = conn.execute("""
            SELECT s.id, p.code, p.name, s.quantity, p.stock
            FROM sales s
            JOIN parts p ON p.id = s.part_id
            WHERE COALESCE(NULLIF(s.sale_group, 0), s.id) = %s
            ORDER BY s.id
        """, (group_id,)).fetchall()

        for sale_id, code, name, qty, stock in rows:
            print(
                f"Sale line {sale_id} | {code} | {name} | "
                f"Sold: {qty} | Current stock: {stock}"
            )
