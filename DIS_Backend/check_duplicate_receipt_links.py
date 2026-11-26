from database import get_connection

with get_connection() as conn:
    rows = conn.execute("""
        SELECT m.id, COUNT(r.id) AS receipt_matches,
               STRING_AGG(r.id::text, ', ') AS receipt_ids
        FROM stock_movements m
        JOIN orders o
          ON m.reference = 'PO ' || o.po
         AND m.part_id = o.part_id
        JOIN receipts r
          ON r.order_id = o.id
         AND r.qty = m.quantity
         AND r.received_date = m.movement_date
        WHERE m.movement_type = 'STOCK IN'
        GROUP BY m.id
        HAVING COUNT(r.id) > 1
        ORDER BY m.id
    """).fetchall()

    print("Movements matching multiple receipts:")
    print(rows if rows else "NONE")
