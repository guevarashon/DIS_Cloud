from pathlib import Path

p = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
s = p.read_text(encoding="utf-8")

start = s.index("    def view_receiving_po_details(self):")
end = s.index("    def refresh_receipts(self):", start)

new = r'''    def view_receiving_po_details(self):
        sel = self.receipt_tree.selection()
        if not sel:
            messagebox.showwarning("Select P.O.", "Select a P.O. first.")
            return
        po = self.receipt_tree.item(sel[0], "values")[0]
        self._open_receiving_po_details(po)

    def _open_receiving_po_details(self, po):
        with connect() as c:
            header = c.execute(
                "SELECT MAX(supplier), MIN(order_date), "
                "(SELECT MAX(r.received_date) FROM receipts r "
                "JOIN orders ox ON ox.id=r.order_id WHERE ox.po=orders.po) "
                "FROM orders WHERE po=%s", (po,)
            ).fetchone()
            rows = c.execute(
                "SELECT p.code,p.name,o.qty_ordered,o.qty_received,"
                "o.qty_ordered-o.qty_received,COALESCE(o.unit_cost,0) "
                "FROM orders o JOIN parts p ON p.id=o.part_id "
                "WHERE o.po=%s ORDER BY o.id", (po,)
            ).fetchall()
            history = c.execute(
                "SELECT r.id,COALESCE(r.invoice_number,''),r.received_date,"
                "p.code,p.name,r.qty,r.unit_cost "
                "FROM receipts r JOIN orders o ON o.id=r.order_id "
                "JOIN parts p ON p.id=o.part_id "
                "WHERE o.po=%s ORDER BY r.id DESC", (po,)
            ).fetchall()

        win = tk.Toplevel(self.root)
        win.title(f"P.O. {po} - Receiving Details")
        self.fit_window(win, 1120, 720, 920, 580)
        ttk.Label(win, text=f"P.O. {po}", font=("Arial", 16, "bold")).pack(
            anchor="w", padx=12, pady=8
        )
        ttk.Label(
            win,
            text=f"Supplier: {header[0] or '-'} | Order Date: {header[1] or '-'} "
                 f"| Received Date: {header[2] or 'Not received yet'}"
        ).pack(anchor="w", padx=12, pady=4)

        ttk.Label(win, text="P.O. Items", font=("Arial", 11, "bold")).pack(
            anchor="w", padx=12, pady=(8, 2)
        )
        tree = self.make_tree(
            win, ("code", "part", "ordered", "received", "remaining", "cost"),
            ("Part Code", "Part Name", "Ordered", "Received", "Remaining", "Unit Cost")
        )
        for row in rows:
            vals = list(row)
            vals[5] = f"PHP {float(vals[5] or 0):,.2f}"
            tree.insert("", "end", values=vals)

        ttk.Label(
            win, text="Individual Receiving Records",
            font=("Arial", 11, "bold")
        ).pack(anchor="w", padx=12, pady=(10, 2))

        hist = self.make_tree(
            win,
            ("id", "invoice", "date", "code", "part", "qty", "cost"),
            ("Receipt ID", "Invoice Number", "Received Date", "Part Code",
             "Part Name", "Qty Received", "Unit Cost")
        )
        for row in history:
            vals = list(row)
            vals[6] = f"PHP {float(vals[6] or 0):,.2f}"
            hist.insert("", "end", iid=str(row[0]), values=vals)

        actions = ttk.Frame(win)
        actions.pack(fill="x", padx=12, pady=8)

        def selected_receipt():
            chosen = hist.selection()
            if not chosen:
                messagebox.showwarning(
                    "Select Receipt", "Select an individual receipt record first.",
                    parent=win
                )
                return None
            return int(chosen[0])

        ttk.Button(
            actions, text="View Receipt",
            command=lambda: self.view_receipt_details(selected_receipt(), win)
            if hist.selection() else messagebox.showwarning(
                "Select Receipt", "Select an individual receipt record first.", parent=win
            )
        ).pack(side="left", padx=4)

        ttk.Button(
            actions, text="Edit Receipt",
            command=lambda: self.edit_receipt(selected_receipt(), po, win)
            if hist.selection() else messagebox.showwarning(
                "Select Receipt", "Select an individual receipt record first.", parent=win
            )
        ).pack(side="left", padx=4)

        ttk.Button(
            actions, text="Delete Receipt",
            command=lambda: self.delete_receipt(selected_receipt(), po, win)
            if hist.selection() else messagebox.showwarning(
                "Select Receipt", "Select an individual receipt record first.", parent=win
            )
        ).pack(side="left", padx=4)

        ttk.Button(
            actions, text="Receive More from This P.O.",
            command=lambda: (win.destroy(), self.open_receive_po_window(po))
        ).pack(side="right", padx=4)

    def view_receipt_details(self, receipt_id, parent=None):
        if receipt_id is None:
            return
        with connect() as c:
            row = c.execute(
                "SELECT r.id,COALESCE(r.invoice_number,''),r.received_date,"
                "o.po,COALESCE(o.supplier,''),p.code,p.name,r.qty,r.unit_cost "
                "FROM receipts r JOIN orders o ON o.id=r.order_id "
                "JOIN parts p ON p.id=o.part_id WHERE r.id=%s",
                (receipt_id,)
            ).fetchone()
        if not row:
            messagebox.showerror("Receipt Not Found", "This receipt no longer exists.", parent=parent)
            return
        win = tk.Toplevel(parent or self.root)
        win.title(f"Receipt #{row[0]} Details")
        self.fit_window(win, 520, 390, 440, 340)
        labels = (
            ("Receipt ID", row[0]), ("Invoice Number", row[1] or "-"),
            ("P.O. Number", row[3]), ("Supplier", row[4] or "-"),
            ("Received Date", row[2]), ("Part Code", row[5]),
            ("Part Name", row[6]), ("Quantity Received", row[7]),
            ("Unit Cost", f"PHP {float(row[8] or 0):,.2f}")
        )
        box = ttk.Frame(win, padding=14)
        box.pack(fill="both", expand=True)
        for label, value in labels:
            line = ttk.Frame(box)
            line.pack(fill="x", pady=4)
            ttk.Label(line, text=f"{label}:", width=20).pack(side="left")
            ttk.Label(line, text=str(value)).pack(side="left")
        ttk.Button(box, text="Close", command=win.destroy).pack(anchor="e", pady=10)

    def edit_receipt(self, receipt_id, po, detail_win):
        if not self._can_perform("manage_receipts"):
            messagebox.showerror(
                "Access Denied", "Your account is not authorized to edit receiving records.",
                parent=detail_win
            )
            return
        with connect() as c:
            row = c.execute(
                "SELECT r.id,r.order_id,r.qty,r.received_date,"
                "COALESCE(r.unit_cost,0),COALESCE(r.invoice_number,''),"
                "o.qty_ordered,o.qty_received,p.stock,p.id "
                "FROM receipts r JOIN orders o ON o.id=r.order_id "
                "JOIN parts p ON p.id=o.part_id WHERE r.id=%s AND o.po=%s",
                (receipt_id, po)
            ).fetchone()
        if not row:
            messagebox.showerror("Receipt Not Found", "This receipt no longer exists.", parent=detail_win)
            return

        win = tk.Toplevel(detail_win)
        win.title(f"Edit Receipt #{receipt_id}")
        self.fit_window(win, 480, 390, 420, 340)
        fields = {}
        form = ttk.Frame(win, padding=14)
        form.pack(fill="both", expand=True)
        values = (
            ("Received Date (YYYY-MM-DD)", str(row[3])),
            ("Invoice Number", str(row[5] or "")),
            ("Quantity Received", str(row[2])),
            ("Unit Cost (PHP)", str(row[4]))
        )
        for i, (label, value) in enumerate(values):
            ttk.Label(form, text=label).grid(row=i, column=0, sticky="w", pady=7)
            entry = ttk.Entry(form, width=30)
            entry.grid(row=i, column=1, sticky="ew", padx=6, pady=7)
            entry.insert(0, value)
            fields[label] = entry
        form.columnconfigure(1, weight=1)

        def save():
            try:
                new_date = fields["Received Date (YYYY-MM-DD)"].get().strip()
                date.fromisoformat(new_date)
                invoice = fields["Invoice Number"].get().strip()
                new_qty = int(fields["Quantity Received"].get().strip())
                new_cost = float(fields["Unit Cost (PHP)"].get().strip())
                if not invoice:
                    raise ValueError("Invoice Number is required.")
                if new_qty <= 0:
                    raise ValueError("Quantity must be greater than zero.")
                if new_cost < 0:
                    raise ValueError("Unit cost cannot be negative.")

                with connect() as c:
                    current = c.execute(
                        "SELECT r.order_id,r.qty,r.received_date,r.unit_cost,"
                        "o.qty_ordered,o.qty_received,p.stock,p.id "
                        "FROM receipts r JOIN orders o ON o.id=r.order_id "
                        "JOIN parts p ON p.id=o.part_id "
                        "WHERE r.id=%s AND o.po=%s FOR UPDATE OF r,o,p",
                        (receipt_id, po)
                    ).fetchone()
                    if not current:
                        raise ValueError("Receipt was not found.")
                    oid, old_qty, old_date, old_cost, ordered, received, stock, pid = current

                    movements = c.execute(
                        "SELECT id FROM stock_movements WHERE receipt_id=%s FOR UPDATE",
                        (receipt_id,)
                    ).fetchall()
                    if len(movements) != 1:
                        raise ValueError(
                            "This receipt does not have exactly one linked Stock Movement. "
                            "No changes were made."
                        )

                    other_received = received - old_qty
                    if other_received + new_qty > ordered:
                        raise ValueError("The edited quantity would exceed the P.O. ordered quantity.")
                    if other_received + new_qty < 0:
                        raise ValueError("The P.O. received balance would become invalid.")

                    delta = new_qty - old_qty
                    if stock + delta < 0:
                        raise ValueError(
                            "There is not enough current stock to reduce this receipt by that amount."
                        )

                    c.execute(
                        "UPDATE receipts SET qty=%s,received_date=%s,unit_cost=%s,invoice_number=%s "
                        "WHERE id=%s",
                        (new_qty, new_date, new_cost, invoice, receipt_id)
                    )
                    c.execute(
                        "UPDATE orders SET qty_received=%s WHERE id=%s",
                        (other_received + new_qty, oid)
                    )
                    c.execute(
                        "UPDATE parts SET stock=stock+%s WHERE id=%s",
                        (delta, pid)
                    )
                    c.execute(
                        "UPDATE stock_movements SET quantity=%s,movement_date=%s "
                        "WHERE receipt_id=%s",
                        (new_qty, new_date, receipt_id)
                    )

                    latest = c.execute(
                        "SELECT MAX(r.id) FROM receipts r JOIN orders o ON o.id=r.order_id "
                        "WHERE o.part_id=%s", (pid,)
                    ).fetchone()[0]
                    if latest == receipt_id:
                        c.execute(
                            "UPDATE parts SET cost=%s WHERE id=%s AND cost=%s",
                            (new_cost, pid, old_cost)
                        )

                win.destroy()
                detail_win.destroy()
                self.refresh_receipts()
                self.refresh_orders()
                self.refresh_parts()
                self.refresh_home()
                self.refresh_history()
                self.refresh_report_summary()
                self._open_receiving_po_details(po)
                messagebox.showinfo("Receipt Updated", f"Receipt #{receipt_id} was updated successfully.")
            except (ValueError, TypeError, psycopg.Error) as err:
                messagebox.showerror("Cannot Update Receipt", str(err), parent=win)

        buttons = ttk.Frame(form)
        buttons.grid(row=5, column=0, columnspan=2, sticky="e", pady=12)
        ttk.Button(buttons, text="Save Changes", command=save).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="left", padx=4)

    def delete_receipt(self, receipt_id, po, detail_win):
        if not self._can_perform("manage_receipts"):
            messagebox.showerror(
                "Access Denied", "Your account is not authorized to delete receiving records.",
                parent=detail_win
            )
            return
        if not messagebox.askyesno(
            "Confirm Receipt Deletion",
            f"Delete receipt #{receipt_id}?\n\n"
            "Its quantity will be deducted from current stock and from the P.O. received total. "
            "This action cannot be undone.",
            parent=detail_win
        ):
            return
        try:
            with connect() as c:
                row = c.execute(
                    "SELECT r.order_id,r.qty,r.unit_cost,o.qty_received,p.stock,"
                    "p.id,o.po FROM receipts r JOIN orders o ON o.id=r.order_id "
                    "JOIN parts p ON p.id=o.part_id WHERE r.id=%s AND o.po=%s "
                    "FOR UPDATE OF r,o,p",
                    (receipt_id, po)
                ).fetchone()
                if not row:
                    raise ValueError("Receipt was not found.")
                oid, qty, old_cost, received, stock, pid, row_po = row

                movements = c.execute(
                    "SELECT id FROM stock_movements WHERE receipt_id=%s FOR UPDATE",
                    (receipt_id,)
                ).fetchall()
                if len(movements) != 1:
                    raise ValueError(
                        "This receipt does not have exactly one linked Stock Movement. "
                        "No changes were made."
                    )
                if received < qty:
                    raise ValueError("The P.O. received balance is inconsistent. Deletion was stopped.")
                if stock < qty:
                    raise ValueError(
                        "Current stock is lower than this receipt quantity. "
                        "Deletion was stopped to prevent negative inventory."
                    )

                latest = c.execute(
                    "SELECT MAX(r.id) FROM receipts r JOIN orders o ON o.id=r.order_id "
                    "WHERE o.part_id=%s", (pid,)
                ).fetchone()[0]
                previous_cost = None
                if latest == receipt_id:
                    previous_cost = c.execute(
                        "SELECT r.unit_cost FROM receipts r JOIN orders o ON o.id=r.order_id "
                        "WHERE o.part_id=%s AND r.id<>%s ORDER BY r.id DESC LIMIT 1",
                        (pid, receipt_id)
                    ).fetchone()

                c.execute("DELETE FROM stock_movements WHERE receipt_id=%s", (receipt_id,))
                c.execute("DELETE FROM receipts WHERE id=%s", (receipt_id,))
                c.execute(
                    "UPDATE orders SET qty_received=qty_received-%s WHERE id=%s",
                    (qty, oid)
                )
                c.execute(
                    "UPDATE parts SET stock=stock-%s WHERE id=%s",
                    (qty, pid)
                )
                if latest == receipt_id and previous_cost:
                    c.execute(
                        "UPDATE parts SET cost=%s WHERE id=%s AND cost=%s",
                        (previous_cost[0], pid, old_cost)
                    )

            detail_win.destroy()
            self.refresh_receipts()
            self.refresh_orders()
            self.refresh_parts()
            self.refresh_home()
            self.refresh_history()
            self.refresh_report_summary()
            self._open_receiving_po_details(po)
            messagebox.showinfo("Receipt Deleted", f"Receipt #{receipt_id} was deleted successfully.")
        except (ValueError, TypeError, psycopg.Error) as err:
            messagebox.showerror("Cannot Delete Receipt", str(err), parent=detail_win)

'''
s = s[:start] + new + s[end:]
p.write_text(s, encoding="utf-8")
print("SUCCESS: Added individual receipt View, Edit, and Delete controls.")
