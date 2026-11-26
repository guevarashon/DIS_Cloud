from database import get_connection

with get_connection() as conn:
    rows = conn.execute("""
        SELECT
            r.id AS receipt_id,
            o.po,
            o.part_id,
            r.qty,
            r.received_date,
            COALESCE(r.invoice_number, '') AS invoice_number,
            COUNT(m.id) AS matching_movements,
            COALESCE(STRING_AGG(m.id::text, ', '), '') AS movement_ids
        FROM receipts r
        JOIN orders o ON o.id = r.order_id
        LEFT JOIN stock_movements m
          ON m.reference = 'PO ' || o.po
         AND m.part_id = o.part_id
         AND m.quantity = r.qty
         AND m.movement_date = r.received_date
         AND m.movement_type = 'STOCK IN'
        GROUP BY r.id, o.po, o.part_id, r.qty,
                 r.received_date, r.invoice_number
        ORDER BY r.id
    """).fetchall()

    print("Receipt ID | P.O. | Part ID | Qty | Date | Invoice | Matching Movements | Movement IDs")
    for row in rows:
        print(row)
