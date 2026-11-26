from database import get_connection

with get_connection() as conn:
    rows = conn.execute("""
        SELECT table_name, column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name IN ('receipts', 'stock_movements')
        ORDER BY table_name, ordinal_position
    """).fetchall()

    for row in rows:
        print(row)
