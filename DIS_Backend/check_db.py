import sys
sys.path.insert(0, r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Backend")
from database import get_connection

with get_connection() as conn:
    print("SERVER HOST:", conn.info.host)
    print("SERVER PORT:", conn.info.port)
    print("DATABASE:", conn.execute("SELECT current_database()").fetchone()[0])
    print("SCHEMA:", conn.execute("SELECT current_schema()").fetchone()[0])
    print("USER:", conn.execute("SELECT current_user").fetchone()[0])
    rows = conn.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = 'orders'
        ORDER BY ordinal_position
    """).fetchall()
    print("ORDERS COLUMNS:", [row[0] for row in rows])
