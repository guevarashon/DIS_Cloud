from pathlib import Path

path = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Backend\main.py")
source = path.read_text(encoding="utf-8-sig")

model_marker = "\n\n@app.get(\"/health\")"
model_code = '''

class ReceiveLine(BaseModel):
    order_id: int = Field(gt=0)
    qty: int = Field(gt=0)


class ReceiveRequest(BaseModel):
    po: str = Field(min_length=1, max_length=100)
    items: list[ReceiveLine] = Field(min_length=1)
'''

if "class ReceiveRequest(BaseModel):" in source:
    raise SystemExit("ReceiveRequest already exists. No changes made.")

if model_marker not in source:
    raise SystemExit("Request model insertion point not found. No changes made.")

source = source.replace(model_marker, model_code + model_marker, 1)

endpoint_marker = '\n@app.post("/orders")'

endpoint_code = '''

@app.post("/receiving")
def record_receiving(
    request: ReceiveRequest,
    user: dict = Depends(require_permission("receiving"))
):
    po = request.po.strip()

    if not po:
        raise HTTPException(
            status_code=400,
            detail="P.O. number is required."
        )

    order_ids = [item.order_id for item in request.items]

    if len(order_ids) != len(set(order_ids)):
        raise HTTPException(
            status_code=400,
            detail="An order item can only appear once in a receiving request."
        )

    received_date = date.today().isoformat()
    total_units = 0
    receipt_results = []

    try:
        with get_connection() as conn:
            # Lock every requested order and its part row.
            # Sorting IDs gives concurrent requests a consistent lock order.
            locked_orders = {}

            for order_id in sorted(order_ids):
                row = conn.execute(
                    """
                    SELECT
                        o.id,
                        o.po,
                        o.part_id,
                        o.qty_ordered,
                        o.qty_received,
                        o.unit_cost,
                        o.confirmed,
                        o.sent,
                        p.stock
                    FROM orders o
                    JOIN parts p ON p.id = o.part_id
                    WHERE o.id = %s
                    FOR UPDATE OF o, p
                    """,
                    (order_id,)
                ).fetchone()

                if not row:
                    raise HTTPException(
                        status_code=404,
                        detail=f"P.O. item {order_id} was not found."
                    )

                locked_orders[order_id] = row

            # Validate all lines before inserting any receipt.
            for item in request.items:
                row = locked_orders[item.order_id]

                (
                    order_id,
                    row_po,
                    part_id,
                    qty_ordered,
                    qty_received,
                    unit_cost,
                    confirmed,
                    sent,
                    stock
                ) = row

                if row_po != po or not confirmed or not sent:
                    raise HTTPException(
                        status_code=409,
                        detail="All items must belong to the same confirmed and sent P.O."
                    )

                remaining = qty_ordered - qty_received

                if remaining <= 0:
                    raise HTTPException(
                        status_code=409,
                        detail=f"P.O. item {order_id} has already been fully received."
                    )

                if item.qty > remaining:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Quantity for item {order_id} exceeds its "
                            f"remaining balance of {remaining}."
                        )
                    )

            # Apply all validated receipt changes in this transaction.
            for item in request.items:
                row = locked_orders[item.order_id]

                (
                    order_id,
                    row_po,
                    part_id,
                    qty_ordered,
                    qty_received,
                    unit_cost,
                    confirmed,
                    sent,
                    stock
                ) = row

                receipt_cost = unit_cost or 0

                result = conn.execute(
                    """
                    INSERT INTO receipts (
                        order_id,
                        qty,
                        received_date,
                        unit_cost
                    )
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        order_id,
                        item.qty,
                        received_date,
                        receipt_cost
                    )
                )

                receipt_id = result.fetchone()[0]

                conn.execute(
                    """
                    UPDATE orders
                    SET qty_received = qty_received + %s
                    WHERE id = %s
                    """,
                    (item.qty, order_id)
                )

                conn.execute(
                    """
                    UPDATE parts
                    SET stock = %s, cost = %s
                    WHERE id = %s
                    """,
                    (stock + item.qty, receipt_cost, part_id)
                )

                conn.execute(
                    """
                    INSERT INTO stock_movements (
                        part_id,
                        movement_type,
                        quantity,
                        reference,
                        notes,
                        movement_date
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        part_id,
                        "STOCK IN",
                        item.qty,
                        f"PO {po}",
                        "Purchase order receiving",
                        received_date
                    )
                )

                total_units += item.qty

                receipt_results.append({
                    "receipt_id": receipt_id,
                    "order_id": order_id,
                    "qty": item.qty,
                    "unit_cost": receipt_cost
                })

        return {
            "message": "Receiving recorded successfully.",
            "po": po,
            "received_date": received_date,
            "item_lines": len(receipt_results),
            "total_units": total_units,
            "receipts": receipt_results
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to record P.O. receiving."
        )
'''

if endpoint_marker not in source:
    raise SystemExit("POST /orders insertion point not found. No changes made.")

source = source.replace(endpoint_marker, endpoint_code + endpoint_marker, 1)

# Create a backup before changing the backend source.
backup = path.with_name("main.py.before_receiving")
if backup.exists():
    raise SystemExit("Backup already exists. No changes made.")

backup.write_text(path.read_text(encoding="utf-8-sig"), encoding="utf-8")
path.write_text(source, encoding="utf-8")

print("Receiving endpoint added.")
print("Original backend source backed up to main.py.before_receiving.")
print("No database records were changed.")