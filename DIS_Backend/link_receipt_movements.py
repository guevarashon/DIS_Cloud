from database import get_connection

with get_connection() as conn:
    unmatched = conn.execute("""
        SELECT r.id, COUNT(m.id)
        FROM receipts r
        JOIN orders o ON o.id = r.order_id
        LEFT JOIN stock_movements m
          ON m.reference = 'PO ' || o.po
         AND m.part_id = o.part_id
         AND m.quantity = r.qty
         AND m.movement_date = r.received_date
         AND m.movement_type = 'STOCK IN'
        GROUP BY r.id
        HAVING COUNT(m.id) <> 1
    """).fetchall()

    duplicates = conn.execute("""
        SELECT m.id, COUNT(r.id)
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
    """).fetchall()

    if unmatched or duplicates:
        raise RuntimeError(
            f"Migration cancelled. Unmatched receipts: {unmatched}; "
            f"duplicate movements: {duplicates}"
        )

    conn.execute("""
        ALTER TABLE stock_movements
        ADD COLUMN IF NOT EXISTS receipt_id BIGINT
        REFERENCES receipts(id)
    """)

    conn.execute("""
        UPDATE stock_movements m
        SET receipt_id = r.id
        FROM receipts r
        JOIN orders o ON o.id = r.order_id
        WHERE m.reference = 'PO ' || o.po
          AND m.part_id = o.part_id
          AND m.quantity = r.qty
          AND m.movement_date = r.received_date
          AND m.movement_type = 'STOCK IN'
          AND m.receipt_id IS NULL
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_stock_movements_receipt_id
        ON stock_movements(receipt_id)
    """)

    result = conn.execute("""
        SELECT COUNT(*)
        FROM receipts r
        JOIN stock_movements m ON m.receipt_id = r.id
    """).fetchone()[0]

    total = conn.execute("SELECT COUNT(*) FROM receipts").fetchone()[0]

    if result != total:
        raise RuntimeError(
            f"Verification failed: {result} of {total} receipts linked."
        )

    print("SUCCESS: Receipt links established.")
    print("Receipts linked:", result)
    print("Total receipts:", total)
