
# Neon PostgreSQL edition of the DIS application.
# It validates the existing schema and never creates, alters, or resets database records.
import tkinter as tk
from tkinter import ttk, messagebox
import psycopg
import calendar
import hashlib
import ctypes
import ctypes.wintypes
import secrets
import os
import subprocess
import urllib.parse
import json
import urllib.request
import urllib.error
import math
import tempfile
import queue
import threading
from pathlib import Path
from datetime import date, datetime

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = ImageTk = None

API_BASE_URL = os.environ.get('DIS_API_URL', 'https://dis-backend-0dyb.onrender.com').strip().rstrip('/')
APP_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AHPartsManager"
APP_DIR.mkdir(parents=True, exist_ok=True)

LOGIN_FILE = APP_DIR / "saved_login.dat"

def api_request(path, method="GET", payload=None, token=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"{API_BASE_URL}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as err:
        try:
            detail = json.loads(err.read().decode("utf-8")).get("detail")
        except Exception:
            detail = None
        raise RuntimeError(str(detail) if detail else f"DIS server returned HTTP {err.code}.") from err
    except urllib.error.URLError as err:
        raise RuntimeError(f"Cannot connect to DIS server at {API_BASE_URL}. Check the server and network.") from err


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte))
    ]


def protect_password(password):
    data = password.encode("utf-8")
    buffer = ctypes.create_string_buffer(data)

    input_blob = DATA_BLOB(
        len(data),
        ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))
    )
    output_blob = DATA_BLOB()

    result = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(input_blob),
        "DIS",
        None,
        None,
        None,
        0,
        ctypes.byref(output_blob)
    )

    if not result:
        raise ctypes.WinError()

    try:
        return ctypes.string_at(
            output_blob.pbData,
            output_blob.cbData
        )
    finally:
        ctypes.windll.kernel32.LocalFree(output_blob.pbData)


def unprotect_password(encrypted):
    buffer = ctypes.create_string_buffer(encrypted)

    input_blob = DATA_BLOB(
        len(encrypted),
        ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))
    )
    output_blob = DATA_BLOB()

    result = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(input_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(output_blob)
    )

    if not result:
        raise ctypes.WinError()

    try:
        return ctypes.string_at(
            output_blob.pbData,
            output_blob.cbData
        ).decode("utf-8")
    finally:
        ctypes.windll.kernel32.LocalFree(output_blob.pbData)


def load_database_url():
    """Load DATABASE_URL from the process environment or this script's .env file."""
    value = os.environ.get("DATABASE_URL", "").strip()
    if value:
        return value

    env_file = Path(__file__).resolve().parent / ".env"
    if env_file.is_file():
        for raw_line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, raw_value = line.split("=", 1)
            if key.strip() == "DATABASE_URL":
                value = raw_value.strip().strip('"').strip("'")
                if value:
                    os.environ["DATABASE_URL"] = value
                    return value

    raise RuntimeError(
        "DATABASE_URL was not found. Keep your Neon connection string in the "
        ".env file beside DIS_Neon.py. Do not share the connection string."
    )


def connect():
    """Open a PostgreSQL connection to the existing Neon database."""
    return psycopg.connect(load_database_url(), connect_timeout=10)


def setup():
    """Verify that the DIS backend is online and its schema validation passed."""
    try:
        result = api_request("/health")
    except Exception as err:
        raise RuntimeError(
            "Cannot connect to the DIS server. Check the server connection.\n"
            + str(err)
        ) from err

    if result.get("status") != "online":
        raise RuntimeError("The DIS backend is not reporting online status.")


def make_hash(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(),
        bytes.fromhex(salt), 300000
    ).hex()


class PartsApp:
    def __init__(self, root):
        self.root = root
        self._sale_async_queue = queue.Queue()
        self._po_async_queue = queue.Queue()
        self.root.after(50, self._process_sale_async_queue)
        self.root.after(50, self._process_po_async_queue)
        self.root.title("DIS - Detailed Information System (Neon PostgreSQL)")
        self.fit_window(self.root, 1280, 820, 900, 620)
        setup()
        self.editing_part_id = None
        self.api_token = None
        self.current_username = None
        self.current_role = "User"
        self.user_permissions = set()
        self._settings_cache = {}
        self.login()


    def fit_window(self, window, width, height, min_width=650, min_height=420):
        """Size and center a window so it always stays inside the current monitor."""
        try:
            window.update_idletasks()
            screen_w = window.winfo_screenwidth()
            screen_h = window.winfo_screenheight()
            # Reserve room for the Windows title bar, taskbar, and display scaling.
            usable_w = max(600, screen_w - 80)
            usable_h = max(420, screen_h - 150)
            target_w = min(int(width), usable_w)
            target_h = min(int(height), usable_h)
            min_w = min(int(min_width), target_w, max(600, screen_w - 80))
            min_h = min(int(min_height), target_h, max(420, screen_h - 150))
            x = max(0, (screen_w - target_w) // 2)
            y = max(0, (screen_h - target_h) // 2)
            window.geometry(f"{target_w}x{target_h}+{x}+{y}")
            window.minsize(min_w, min_h)
            window.maxsize(usable_w, usable_h)
            window.resizable(True, True)
        except tk.TclError:
            pass

    def load_settings(self):
        result = api_request("/settings", token=self.api_token)
        settings = result.get("settings", {}) or {}
        defaults = {
            "global_markup_percent": "0",
            "vat_percent": "12",
            "inventory_categories": "Automotive parts\nMaintenance parts\nEquipment parts",
        }
        self._settings_cache = {**defaults, **settings}

    def get_setting(self, key, default=""):
        return self._settings_cache.get(key, default)

    def save_setting(self, key, value):
        # Persistence is handled by PUT /settings.
        self._settings_cache[key] = str(value)

    def get_inventory_categories(self):
        raw = self.get_setting(
            "inventory_categories",
            "Automotive parts\nMaintenance parts\nEquipment parts"
        )
        values = [line.strip() for line in raw.splitlines() if line.strip()]
        return values or ["Uncategorized"]

    def markup_for_part(self, markup_mode, item_markup):
        if str(markup_mode or "global").lower() == "individual" and item_markup is not None:
            return float(item_markup)
        return float(self.get_setting("global_markup_percent", "0") or 0)

    def get_part_pricing(self, part_code):
        try:
            query = urllib.parse.urlencode({"search": part_code.strip()})
            result = api_request(
                f"/inventory?{query}",
                token=self.api_token
            )

            row = next(
                (
                    item for item in result.get("inventory", [])
                    if item.get("code", "").strip().casefold()
                    == part_code.strip().casefold()
                ),
                None
            )

            if not row:
                return None

            cost = float(row.get("cost") or 0)
            selling_price = float(row.get("selling_price") or 0)

            if str(row.get("pricing_mode") or "markup").lower() == "manual":
                markup = None
            else:
                markup_mode = row.get("markup_mode", "global")
                item_markup = row.get("markup_percent")

                if str(markup_mode or "global").lower() == "individual" and item_markup is not None:
                    markup = float(item_markup)
                else:
                    markup = float(self.get_setting("global_markup_percent", "0") or 0)

            return cost, markup, round(selling_price, 2)

        except (RuntimeError, KeyError, TypeError, ValueError) as err:
            messagebox.showerror("Part Pricing Error", str(err))
            return None

    @staticmethod
    def set_entry_text(entry, value):
        try:
            entry.configure(state="normal")
        except tk.TclError:
            pass
        entry.delete(0, "end")
        if value is not None:
            entry.insert(0, str(value))
        try:
            entry.configure(state="readonly")
        except tk.TclError:
            pass

    @staticmethod
    def auto_post_combobox(widget):
        """Show clickable suggestions in a non-focus-stealing popup.

        Tk's native ttk.Combobox popup takes keyboard focus on Windows, which
        interrupts typing. This Listbox popup is a separate, non-activating
        window; the editable combobox retains focus while the list stays open.
        """
        if not widget or not widget.winfo_exists():
            return
        try:
            if widget.cget("state") == "readonly":
                return
            values = [str(v) for v in widget.cget("values")]
            if not values:
                popup = getattr(widget, "_autocomplete_popup", None)
                if popup and popup.winfo_exists():
                    popup.destroy()
                return

            popup = getattr(widget, "_autocomplete_popup", None)
            if popup is None or not popup.winfo_exists():
                popup = tk.Toplevel(widget.winfo_toplevel())
                popup.withdraw()
                popup.overrideredirect(True)
                try:
                    popup.attributes("-topmost", True)
                except tk.TclError:
                    pass
                listbox = tk.Listbox(popup, activestyle="none", exportselection=False)
                listbox.pack(fill="both", expand=True)
                widget._autocomplete_popup = popup
                widget._autocomplete_listbox = listbox

                def choose(event=None):
                    lb = widget._autocomplete_listbox
                    selection = lb.curselection()
                    if not selection:
                        return "break"
                    chosen = lb.get(selection[0])
                    widget.set(chosen)
                    try:
                        widget.icursor("end")
                        widget.focus_set()
                    except tk.TclError:
                        pass
                    popup.withdraw()
                    widget.event_generate("<<ComboboxSelected>>")
                    return "break"

                listbox.bind("<ButtonRelease-1>", choose)
                listbox.bind("<Return>", choose)
                widget.bind("<Escape>", lambda e: (popup.withdraw(), "break"), add="+")
                widget.bind("<Down>", lambda e: (widget._autocomplete_listbox.selection_set(0), "break")
                            if widget._autocomplete_listbox.size() else None, add="+")

            lb = widget._autocomplete_listbox
            lb.delete(0, "end")
            for value in values:
                lb.insert("end", value)
            height = min(max(len(values), 1), 8)
            lb.configure(height=height)
            popup.update_idletasks()
            x = widget.winfo_rootx()
            y = widget.winfo_rooty() + widget.winfo_height()
            width = max(widget.winfo_width(), popup.winfo_reqwidth())
            popup.geometry(f"{width}x{popup.winfo_reqheight()}+{x}+{y}")
            popup.deiconify()
            popup.lift()
            # Do not focus the popup: the user can continue typing in the field.
            widget.focus_set()
        except tk.TclError:
            pass

    @staticmethod
    def set_editable_entry_text(entry, value):
        if not entry:
            return
        try:
            entry.configure(state="normal")
        except tk.TclError:
            pass
        entry.delete(0, "end")
        if value is not None:
            entry.insert(0, str(value))

    def _sale_item_for_widget(self, widget):
        for item in getattr(self, "sale_items", []):
            if widget in (item.get("part"), item.get("part_name")):
                return item
        return None


    def sale_part_search(self, event=None):
        widget = getattr(event, "widget", None) if event is not None else None
        item = self._sale_item_for_widget(widget)
        if not item:
            return

        is_name_field = widget is item.get("part_name")
        raw = widget.get().strip()
        term = raw.split(" | ", 1)[0].strip()

        old = getattr(widget, "_sale_search_after_id", None)
        if old:
            try:
                widget.after_cancel(old)
            except tk.TclError:
                pass

        if not term:
            widget.configure(values=[])
            widget._sale_search_rows = []
            popup = getattr(widget, "_autocomplete_popup", None)
            if popup and popup.winfo_exists():
                popup.withdraw()
            self.set_entry_text(item.get("price"), "")
            return

        widget._sale_search_after_id = widget.after(
            120,
            lambda w=widget, t=term, n=is_name_field:
                self._perform_sale_part_search(w, t, n)
        )

    def _perform_sale_part_search(self, widget, term, is_name_field):
        try:
            if not widget.winfo_exists():
                return

            current = widget.get().strip().split(" | ", 1)[0].strip()
            if current.casefold() != term.casefold():
                return

            rows = [
                part for part in getattr(self, "_sale_parts_cache", [])
                if term.casefold() in part.get("code", "").casefold()
                or term.casefold() in part.get("name", "").casefold()
            ][:30]

            widget._sale_search_rows = rows
            widget._sale_search_term = term.casefold()

            if is_name_field:
                values = [
                    f"{part['name']} | {part['code']}" for part in rows
                ]
            else:
                values = [
                    f"{part['code']} | {part['name']}" for part in rows
                ]

            widget.configure(values=values)
            self.auto_post_combobox(widget)

        except (RuntimeError, KeyError, TypeError, tk.TclError) as err:
            messagebox.showerror("Sales Part Search Error", str(err))

    def fill_sale_price(self, event=None):
        widget = getattr(event, "widget", None) if event is not None else None
        item = self._sale_item_for_widget(widget)
        if not item:
            return

        old = getattr(widget, "_sale_search_after_id", None)
        if old:
            try:
                widget.after_cancel(old)
            except tk.TclError:
                pass

        part_widget = item["part"]
        name_widget = item["part_name"]
        is_name_field = widget is name_widget
        value = widget.get().strip().split(" | ", 1)[0].strip()

        part = next(
            (
                row for row in getattr(self, "_sale_parts_cache", [])
                if row.get("name" if is_name_field else "code", "").casefold() == value.casefold()
                or row.get("code" if is_name_field else "name", "").casefold() == value.casefold()
            ),
            None
        ) if value else None

        if not part:
            other_widget = part_widget if is_name_field else name_widget
            self.set_editable_entry_text(other_widget, "")
            self.set_entry_text(item["price"], "")
            item["_sale_priced_code"] = ""
            return

        code = part.get("code", "")
        self.set_editable_entry_text(part_widget, code)
        self.set_editable_entry_text(name_widget, part.get("name", ""))

        if item.get("_sale_priced_code") == code and item["price"].get():
            return

        item["_sale_priced_code"] = code
        self.set_entry_text(item["price"], "")

        def load_price():
            query = urllib.parse.urlencode({"search": code.strip()})
            result = api_request(f"/inventory?{query}", token=self.api_token)
            row = next(
                (r for r in result.get("inventory", [])
                 if str(r.get("code", "")).strip().casefold() == code.strip().casefold()),
                None
            )
            return round(float(row.get("selling_price") or 0), 2) if row else None

        def apply_price(result):
            if isinstance(result, Exception):
                messagebox.showerror("Part Pricing Error", str(result))
                return
            try:
                if not part_widget.winfo_exists() or not item["price"].winfo_exists():
                    return
                current = part_widget.get().strip().split(" | ", 1)[0].strip()
                if current.casefold() == code.casefold() and item.get("_sale_priced_code") == code:
                    self.set_entry_text(item["price"], f"{result:.2f}" if result is not None else "")
            except tk.TclError:
                return

        self._run_sale_async(load_price, apply_price)

    def fill_customer_order_price(self, event=None):
        if not hasattr(self, "co_fields"):
            return

        code = self.co_fields["part"].get().strip()
        if not code:
            self.set_entry_text(self.co_fields["price"], "")
            return

        try:
            query = urllib.parse.urlencode({"search": code})
            result = api_request(
                f"/customer-orders/parts?{query}",
                token=self.api_token
            )

            row = next(
                (
                    item for item in result.get("parts", [])
                    if item.get("code", "").strip().casefold() == code.casefold()
                ),
                None
            )

            price = f"{float(row.get('selling_price') or 0):.2f}" if row else ""
            self.set_entry_text(self.co_fields["price"], price)

        except (RuntimeError, TypeError, ValueError) as err:
            self.set_entry_text(self.co_fields["price"], "")
            messagebox.showerror("Customer Order Price", str(err))

    def _banner_image(self, parent, width, height):
        """Render the DIS logo at a restrained size on a neutral background."""
        image_path = Path(__file__).resolve().parent / "assets" / "dis_cloud_logo.png"
        if not image_path.exists() or Image is None:
            return None
        try:
            target_w, target_h = max(1, int(width)), max(1, int(height))
            canvas = Image.new("RGBA", (target_w, target_h), (52, 58, 64, 255))
            logo = Image.open(image_path).convert("RGBA")
            logo.thumbnail((int(target_w * 0.82), int(target_h * 0.78)), Image.Resampling.LANCZOS)
            x = (target_w - logo.width) // 2
            y = (target_h - logo.height) // 2
            canvas.alpha_composite(logo, (x, y))
            photo = ImageTk.PhotoImage(canvas.convert("RGB"))
            parent._dis_banner_photo = photo
            return photo
        except Exception:
            return None

    def login(self):
        for w in self.root.winfo_children():
            w.destroy()

        self.root.title("DIS - Detailed Information System (Neon PostgreSQL)")
        self.root.configure(bg="#e7e9ec")
        self.fit_window(self.root, 1280, 820, 980, 640)
        self.root.update_idletasks()

        login_style = ttk.Style()
        try:
            login_style.theme_use("clam")
        except tk.TclError:
            pass
        login_style.configure("TButton", background="#dfe3e6", foreground="#343a40",
                              bordercolor="#cbd0d4", padding=(10, 7), font=("Arial", 9, "bold"))
        login_style.map("TButton", background=[("active", "#cbd0d4"), ("pressed", "#b9c0c5")],
                        foreground=[("disabled", "#92999f")])
        login_style.configure("TCheckbutton", background="white", foreground="#596168",
                              font=("Arial", 9))
        login_style.map("TCheckbutton", background=[("active", "white")],
                        foreground=[("active", "#343a40")])
        login_style.configure("TEntry", fieldbackground="white", foreground="#343a40",
                              bordercolor="#cbd0d4", padding=6)

        shell = tk.Frame(self.root, bg="#e7e9ec")
        shell.pack(fill="both", expand=True)
        shell.grid_rowconfigure(0, weight=1)
        shell.grid_columnconfigure(0, weight=11, uniform="login")
        shell.grid_columnconfigure(1, weight=9, uniform="login")

        # Left brand panel: universal DIS identity, with no industry-specific imagery.
        left = tk.Frame(shell, bg="#343a40")
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_rowconfigure(0, weight=1)
        left.grid_columnconfigure(0, weight=1)
        left_content = tk.Frame(left, bg="#343a40")
        left_content.grid(row=0, column=0, sticky="nsew", padx=28, pady=26)
        left_content.grid_columnconfigure(0, weight=1)
        left_content.grid_rowconfigure(1, weight=1)

        tk.Label(left_content, text="WELCOME TO", bg="#343a40", fg="#d9dee2",
                 font=("Arial", 12, "bold")).grid(row=0, column=0, pady=(12, 4))
        logo_path = Path(__file__).resolve().parent / "assets" / "dis_cloud_logo.png"
        logo_photo = None
        if Image is not None and logo_path.exists():
            try:
                logo = Image.open(logo_path).convert("RGBA")
                logo.thumbnail((520, 340), Image.Resampling.LANCZOS)
                logo_photo = ImageTk.PhotoImage(logo)
            except Exception:
                logo_photo = None
        if logo_photo:
            logo_label = tk.Label(left_content, image=logo_photo, bg="#343a40", bd=0)
            logo_label.image = logo_photo
            logo_label.grid(row=1, column=0, sticky="nsew", pady=8)
        else:
            tk.Label(left_content, text="DIS", bg="#343a40", fg="white",
                     font=("Arial", 64, "bold")).grid(row=1, column=0, sticky="nsew")
        tk.Label(left_content, text="Manage - Organize - Grow", bg="#343a40", fg="#f1f3f4",
                 font=("Arial", 17, "bold")).grid(row=2, column=0, pady=(4, 10))
        tk.Label(left_content, text="A flexible information system for every business.",
                 bg="#343a40", fg="#d9dee2", font=("Arial", 11)).grid(row=3, column=0, pady=(0, 12))

        # Right side login card. All controls remain in the visible card area.
        right = tk.Frame(shell, bg="#e7e9ec")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)
        card = tk.Frame(right, bg="white", highlightthickness=2,
                        highlightbackground="#cbd0d4", padx=34, pady=25)
        card.grid(row=0, column=0, padx=28, pady=28, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)

        tk.Label(card, text="LOGIN TO DIS", bg="#596168", fg="white",
                 font=("Arial", 22, "bold"), pady=15).grid(row=0, column=0, sticky="ew", pady=(0, 22))
        tk.Label(card, text="Username", bg="white", fg="#263b2c",
                 font=("Arial", 10, "bold")).grid(row=1, column=0, sticky="w")
        username = ttk.Entry(card, font=("Arial", 12))
        username.grid(row=2, column=0, sticky="ew", ipady=8, pady=(5, 14))

        tk.Label(card, text="Password", bg="white", fg="#263b2c",
                 font=("Arial", 10, "bold")).grid(row=3, column=0, sticky="w")
        password = ttk.Entry(card, font=("Arial", 12), show="*")
        password.grid(row=4, column=0, sticky="ew", ipady=8, pady=(5, 10))

        options = tk.Frame(card, bg="white")
        options.grid(row=5, column=0, sticky="ew", pady=(0, 12))
        show_password_var = tk.BooleanVar(value=False)
        def toggle_login_password_visibility():
            password.configure(show="" if show_password_var.get() else "*")
        ttk.Checkbutton(options, text="Show Password", variable=show_password_var,
                        command=toggle_login_password_visibility).pack(side="right")
        remember_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text="Remember Me", variable=remember_var).pack(side="left")

        # Load saved login details
        if LOGIN_FILE.exists():
            try:
                saved = LOGIN_FILE.read_bytes()
                saved_username, encrypted_password = saved.split(b"\n", 1)
                saved_password = unprotect_password(encrypted_password)
                username.insert(0, saved_username.decode("utf-8"))
                password.insert(0, saved_password)
                remember_var.set(True)
            except Exception:
                try:
                    LOGIN_FILE.unlink()
                except OSError:
                    pass

        def do_login():
            u = username.get().strip()
            p = password.get()

            if not u or not p:
                messagebox.showwarning(
                    "Required",
                    "Enter your username and password."
                )
                return

            try:
                result = api_request(
                    "/auth/login",
                    method="POST",
                    payload={"username": u, "password": p}
                )
            except Exception as err:
                messagebox.showerror(
                    "Login Failed",
                    str(err),
                    parent=self.root
                )
                return

            try:
                if remember_var.get():
                    encrypted = protect_password(p)
                    LOGIN_FILE.write_bytes(
                        u.encode("utf-8") + bytes([10]) + encrypted
                    )
                elif LOGIN_FILE.exists():
                    LOGIN_FILE.unlink()
            except Exception as err:
                messagebox.showerror(
                    "Remember Me Error",
                    "Could not save login details: " + str(err),
                    parent=self.root
                )
                return

            self.api_token = result["access_token"]
            self.current_username = result.get("username", u)
            self.current_role = result.get("role", "User") or "User"
            self.user_permissions = set(result.get("permissions", []))
            try:
                self.load_settings()
            except Exception as err:
                self.api_token = None
                self.current_username = None
                self.current_role = "User"
                self.user_permissions = set()
                messagebox.showerror(
                    "Settings Load Failed",
                    "Could not load application settings. Please try logging in again.\n\n" + str(err),
                    parent=self.root
                )
                return
            self.dashboard()


        login_button = tk.Button(card, text="LOGIN", command=do_login,
                                 bg="#668a73", fg="white", activebackground="#526f5c",
                                 activeforeground="white", relief="flat", bd=0,
                                 font=("Arial", 15, "bold"), cursor="hand2", pady=12)
        login_button.grid(row=6, column=0, sticky="ew", pady=(5, 10))


        utility_row = tk.Frame(card, bg="white")
        utility_row.grid(row=8, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(utility_row, text="Settings", command=lambda: messagebox.showinfo(
            "DIS Settings", "System settings are available after you log in.", parent=self.root
        )).pack(side="left", expand=True, fill="x", padx=(0, 6))
        ttk.Button(utility_row, text="Exit", command=self.root.destroy).pack(
            side="left", expand=True, fill="x", padx=(6, 0)
        )
        tk.Label(card, text="Your Trusted Information Management Solution",
                 bg="white", fg="#69727a", font=("Arial", 9, "italic")).grid(
                     row=9, column=0, pady=(18, 0))

        password.bind("<Return>", lambda e: do_login())
        username.focus()

    PERMISSION_LABELS = (
        ("inventory", "Parts Inventory"),
        ("orders", "Parts Ordered / Purchase Orders"),
        ("unsend_purchase_orders", "Can Unsend and Delete P.O."),
        ("receiving", "Parts Received"),
        ("manage_receipts", "Edit and Delete Receiving Records"),
        ("sales", "Item Release / Sales"),
        ("customer_orders", "Customer Orders"),
        ("customers", "View Customers"),
        ("add_customers", "Add Customers"),
        ("edit_customers", "Edit Customers"),
        ("delete_customers", "Delete Customers"),
        ("suppliers", "Supplier Management"),
        ("history", "Stock History"),
        ("reports", "Reports / Backup"),
        ("settings", "Dashboard Settings"),
        ("edit_inventory", "Edit Existing Inventory Items"),
        ("delete_inventory", "Archive / Delete Inventory Items"),
        ("delete_posted_sales", "Edit and Delete Released Sales"),
    )

    def _load_user_permissions(self, username):
        result = api_request("/auth/me", token=self.api_token)
        if not result.get("authenticated"):
            raise RuntimeError("The current session is no longer authenticated.")
        if result.get("username") != username:
            raise RuntimeError("The authenticated account does not match the requested user.")
        return set(result.get("permissions", []))

    def _can_access(self, permission_key):
        return self.current_role == "Administrator" or permission_key in getattr(self, "user_permissions", set())

    def _can_perform(self, permission_key):
        """Check a separately assignable sensitive action permission."""
        return self.current_role == "Administrator" or permission_key in getattr(self, "user_permissions", set())

    def dashboard(self):
        """Build a compact, neutral dashboard with a scrollable navigation menu."""
        for widget in self.root.winfo_children():
            widget.destroy()

        self.root.title("DIS - Detailed Information System (Neon PostgreSQL)")
        self.root.configure(bg="#e7e9ec")
        self.root.update_idletasks()

        # Neutral application palette: charcoal, soft grey and restrained green.
        colors = {
            "page": "#e7e9ec", "panel": "#f4f5f6", "sidebar": "#343a40",
            "sidebar_hover": "#4b535b", "accent": "#668a73", "accent_dark": "#526f5c",
            "text": "#252a2e", "muted": "#69727a", "white": "#ffffff",
            "line": "#cbd0d4", "tile": "#f8f9fa", "tile_edge": "#d5d9dc"
        }

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=colors["panel"])
        style.configure("TLabel", background=colors["panel"], foreground=colors["text"])
        style.configure("TNotebook", background=colors["page"], borderwidth=0)
        style.configure("TNotebook.Tab", background="#d9dde0", foreground=colors["text"], padding=(10, 6))
        style.map("TNotebook.Tab", background=[("selected", colors["white"])], foreground=[("selected", colors["text"])])
        style.configure("TButton", padding=(8, 5))
        style.configure("Treeview", rowheight=25, background="#ffffff", fieldbackground="#ffffff", foreground="#252a2e")
        style.configure("Treeview.Heading", background="#dfe3e6", foreground="#252a2e", font=("Arial", 9, "bold"))

        # Compact header: use a small DIS monogram instead of a full-width logo image.
        header = tk.Frame(self.root, bg="#f4f5f6", height=76,
                          highlightthickness=1, highlightbackground=colors["line"])
        header.pack(fill="x")
        header.pack_propagate(False)
        mark = tk.Frame(header, bg=colors["accent_dark"], width=48, height=48)
        mark.pack(side="left", padx=(18, 10), pady=14)
        mark.pack_propagate(False)
        tk.Label(mark, text="DIS", bg=colors["accent_dark"], fg="white",
                 font=("Arial", 15, "bold")).pack(expand=True)
        title_area = tk.Frame(header, bg="#f4f5f6")
        title_area.pack(side="left", fill="y", pady=12)
        tk.Label(title_area, text="DETAILED INFORMATION SYSTEM", bg="#f4f5f6",
                 fg=colors["text"], font=("Arial", 13, "bold")).pack(anchor="w")
        tk.Label(title_area, text="Business workspace", bg="#f4f5f6",
                 fg=colors["muted"], font=("Arial", 9)).pack(anchor="w", pady=(2, 0))
        tk.Label(header, text=f"{self.current_username}  |  {self.current_role}",
                 bg="#f4f5f6", fg=colors["muted"], font=("Arial", 9, "bold")).pack(side="right", padx=20)

        body = tk.Frame(self.root, bg=colors["page"])
        body.pack(fill="both", expand=True)

        # Sidebar navigation lives in a scrollable area so no menu item is cut off
        # on shorter screens or with Windows display scaling.
        sidebar = tk.Frame(body, bg=colors["sidebar"], width=232)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="MAIN MENU", bg=colors["sidebar"], fg="#c4cbd0",
                 font=("Arial", 9, "bold")).pack(anchor="w", padx=16, pady=(15, 8))

        nav_area = tk.Frame(sidebar, bg=colors["sidebar"])
        nav_area.pack(fill="both", expand=True)
        nav_canvas = tk.Canvas(nav_area, bg=colors["sidebar"], highlightthickness=0, bd=0)
        nav_scroll = ttk.Scrollbar(nav_area, orient="vertical", command=nav_canvas.yview)
        nav_canvas.configure(yscrollcommand=nav_scroll.set)
        nav_scroll.pack(side="right", fill="y")
        nav_canvas.pack(side="left", fill="both", expand=True)
        nav_inner = tk.Frame(nav_canvas, bg=colors["sidebar"])
        nav_window = nav_canvas.create_window((0, 0), window=nav_inner, anchor="nw")
        nav_inner.bind("<Configure>", lambda _e: nav_canvas.configure(scrollregion=nav_canvas.bbox("all")))
        nav_canvas.bind("<Configure>", lambda e: nav_canvas.itemconfigure(nav_window, width=e.width))
        nav_canvas.bind_all("<MouseWheel>", lambda e: nav_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units") if nav_canvas.winfo_exists() else None)

        tabs = ttk.Notebook(body, style="Hidden.TNotebook")
        style.layout("Hidden.TNotebook.Tab", [])
        tabs.pack(side="left", fill="both", expand=True, padx=9, pady=9)
        self.tabs = tabs

        self.home = ttk.Frame(tabs, padding=15)
        self.inventory = ttk.Frame(tabs, padding=12)
        self.orders = ttk.Frame(tabs, padding=12)
        self.receiving = ttk.Frame(tabs, padding=12)
        self.sales = ttk.Frame(tabs, padding=12)
        self.customer_orders = ttk.Frame(tabs, padding=12)
        self.customers = ttk.Frame(tabs, padding=12)
        self.suppliers = ttk.Frame(tabs, padding=12)
        self.history = ttk.Frame(tabs, padding=12)
        self.reports = ttk.Frame(tabs, padding=12)
        self.settings = ttk.Frame(tabs, padding=12)
        self.control = ttk.Frame(tabs, padding=12)

        tabs.add(self.home, text="Dashboard")
        page_options = [
            ("Parts Inventory", self.inventory, "inventory"),
            ("Purchase Orders", self.orders, "orders"),
            ("Parts Receiving", self.receiving, "receiving"),
            ("Item Release / Sales", self.sales, "sales"),
            ("Customer Orders", self.customer_orders, "customer_orders"),
            ("Customers", self.customers, "customers"),
            ("Suppliers", self.suppliers, "suppliers"),
            ("Stock History", self.history, "history"),
            ("Reports / Backup", self.reports, "reports"),
            ("Settings", self.settings, "settings"),
        ]
        if self.current_role == "Administrator":
            page_options.append(("Administrator Control", self.control, "admin_control"))
        for label, page, permission in page_options:
            if self._can_access(permission) or (permission == "admin_control" and self.current_role == "Administrator"):
                tabs.add(page, text=label)

        nav_items = [("Dashboard", self.home, None)]
        nav_items.extend((f"{label}", page, permission) for label, page, permission in page_options)
        for label, page, permission in nav_items:
            if permission and not (self._can_access(permission) or (permission == "admin_control" and self.current_role == "Administrator")):
                continue
            tk.Button(nav_inner, text=label, anchor="w", padx=13, pady=8,
                      bg=colors["sidebar"], fg="#f1f3f4", activebackground=colors["sidebar_hover"],
                      activeforeground="white", relief="flat", bd=0, cursor="hand2",
                      font=("Arial", 9, "bold"), command=lambda target=page: self.tabs.select(target)).pack(fill="x", padx=7, pady=2)

        tk.Frame(nav_inner, bg="#596168", height=1).pack(fill="x", padx=12, pady=9)
        if self.current_role == "Administrator":
            tk.Button(nav_inner, text="ADMIN CONTROL", anchor="w", padx=13, pady=8,
                      bg="#596168", fg="white", activebackground="#68727a", relief="flat",
                      font=("Arial", 9, "bold"), command=lambda: self.tabs.select(self.control)).pack(fill="x", padx=7, pady=2)
        tk.Button(sidebar, text="LOG OUT", anchor="w", padx=13, pady=9,
                  bg="#596168", fg="white", activebackground="#68727a", relief="flat",
                  font=("Arial", 9, "bold"), cursor="hand2", command=self.login).pack(side="bottom", fill="x", padx=8, pady=10)

        self._page_builders = {
            self.inventory: self.build_inventory,
            self.orders: self.build_orders,
            self.receiving: self.build_receiving,
            self.sales: self.build_sales,
            self.customer_orders: self.build_customer_orders,
            self.customers: self.build_customers,
            self.suppliers: self.build_suppliers,
            self.history: self.build_history,
            self.reports: self.build_reports,
            self.settings: self.build_settings,
        }

        if self.current_role == "Administrator":
            self._page_builders[self.control] = self.build_admin_control

        self._built_pages = {self.home}
        self.build_home()
        self.tabs.bind("<<NotebookTabChanged>>", self._on_dashboard_tab_changed)

    def _on_dashboard_tab_changed(self, event=None):
        selected = self.tabs.select()
        if not selected:
            return

        page = self.root.nametowidget(selected)
        builder = self._page_builders.get(page)

        if builder is None or page in self._built_pages:
            return

        builder()
        self._built_pages.add(page)

    def build_home(self):
        ttk.Label(self.home, text="Dashboard Overview", font=("Arial", 18, "bold")).pack(anchor="w", pady=(2, 3))
        ttk.Label(self.home, text="Manage your information, operations and business activity in one place.",
                  font=("Arial", 10)).pack(anchor="w", pady=(0, 12))

        self.home_box = ttk.Frame(self.home)
        self.home_box.pack(fill="x", expand=False, pady=(0, 8))
        self.refresh_home()

        tile_options = [
            ("PARTS INVENTORY", "View, add and update stock", self.inventory, "#667b70"),
            ("PURCHASE ORDERS", "Create and track supplier P.O.s", self.orders, "#667786"),
            ("PARTS RECEIVING", "Receive ordered stock", self.receiving, "#687e80"),
            ("ITEM RELEASE / SALES", "Release items and record sales", self.sales, "#8a8069"),

            ("CUSTOMERS", "Manage customer records", self.customers, "#697f87"),
            ("SUPPLIERS", "Manage supplier records", self.suppliers, "#707b85"),
            ("STOCK HISTORY", "Review inventory movements", self.history, "#667887"),
            ("REPORTS / BACKUP", "Reports and database backup", self.reports, "#64747f"),
            ("SETTINGS", "Company and system settings", self.settings, "#737b82"),
        ]
        if self.current_role == "Administrator":
            tile_options.append(("ADMIN CONTROL", "Manage permissions and controls", self.control, "#777b80"))
        permission_by_frame = {
            self.inventory: "inventory", self.orders: "orders", self.receiving: "receiving",
            self.sales: "sales", self.customer_orders: "customer_orders", self.customers: "customers",
            self.suppliers: "suppliers", self.history: "history", self.reports: "reports",
            self.settings: "settings", self.control: "admin_control"
        }
        tile_options = [item for item in tile_options if self._can_access(permission_by_frame[item[2]])]
        tile_grid = tk.Frame(self.home, bg="#e7e9ec")
        tile_grid.pack(fill="both", expand=True, pady=(4, 0))
        for index, (title, subtitle, target, color) in enumerate(tile_options):
            row, col = divmod(index, 3)
            tile = tk.Frame(tile_grid, bg=color, padx=10, pady=9, highlightthickness=1,
                            highlightbackground="#d5d9dc", cursor="hand2")
            tile.grid(row=row, column=col, sticky="nsew", padx=7, pady=7)
            tile_grid.grid_columnconfigure(col, weight=1, uniform="dis_tiles")
            tile_grid.grid_rowconfigure(row, weight=1, uniform="dis_rows")
            tk.Label(tile, text=title, bg=color, fg="white", font=("Arial", 10, "bold"),
                     wraplength=220, justify="center").pack(fill="x", pady=(8, 10))
            tk.Label(tile, text=subtitle, bg=color, fg="#f3f4f5", font=("Arial", 8),
                     wraplength=220, justify="center").pack(fill="x", pady=(0, 8))
            tile.bind("<Button-1>", lambda _event, frame=target: self.tabs.select(frame))
            for child in tile.winfo_children():
                child.bind("<Button-1>", lambda _event, frame=target: self.tabs.select(frame))

    def refresh_home(self):
        box = self.home_box
        self._home_refresh_id = getattr(self, "_home_refresh_id", 0) + 1
        refresh_id = self._home_refresh_id

        if not box.winfo_exists():
            return

        for widget in box.winfo_children():
            widget.destroy()

        ttk.Label(box, text="Loading dashboard summary...").pack(
            side="left", padx=10, pady=12
        )

        def update_summary(result):
            if refresh_id != self._home_refresh_id:
                return
            if not box.winfo_exists():
                return

            for widget in box.winfo_children():
                widget.destroy()

            if isinstance(result, Exception):
                ttk.Label(
                    box, text="Dashboard summary unavailable"
                ).pack(side="left", padx=10, pady=12)
                return

            for label, value in [
                ("Total Parts", result["total_parts"]),
                ("Open Orders", result["open_orders"]),
                ("Low Stock Items", result["low_stock"]),
                ("Units Received Today", result["received_today"])
            ]:
                card = ttk.LabelFrame(box, text=label, padding=18)
                card.pack(
                    side="left", fill="both",
                    expand=True, padx=5
                )
                ttk.Label(
                    card, text=str(value),
                    font=("Arial", 23, "bold")
                ).pack()

        self._run_sale_async(
            lambda: api_request(
                "/dashboard/summary",
                token=self.api_token
            ),
            update_summary
        )

    def build_inventory(self):
        ttk.Label(self.inventory, text="Parts Inventory", font=("Arial", 17, "bold")).pack(anchor="w")
        actions = ttk.Frame(self.inventory)
        actions.pack(fill="x", pady=8)
        ttk.Button(actions, text="Add Part Number", command=lambda: self.open_part_editor()).pack(side="left", padx=4)
        ttk.Label(actions, text="Search parts:").pack(side="left", padx=(18, 5))
        self.part_search = ttk.Entry(actions, width=32)
        self.part_search.pack(side="left")
        self.part_search.bind("<KeyRelease>", self.search_parts_local)
        ttk.Button(actions, text="Clear Search", command=lambda: (self.part_search.delete(0, "end"), self.search_parts_local())).pack(side="left", padx=5)
        ttk.Button(actions, text="Refresh Inventory", command=self.refresh_parts).pack(side="left", padx=5)
        ttk.Button(actions, text="Edit Selected Part", command=self.open_selected_part_editor).pack(side="left", padx=5)
        ttk.Button(actions, text="Archive Selected Part", command=self.delete_part).pack(side="left", padx=5)
        self.part_tree = self.make_tree(
            self.inventory, ("id", "code", "name", "qty", "unit", "cost", "sales_price"),
            ("ID", "Part Number", "Part Name", "Qty", "Unit", "Purchase Cost (PHP)", "Sales Price (PHP)")
        )
        self.part_tree.column("id", width=0, stretch=False)
        self.part_tree.column("qty", width=85, anchor="center")
        self.part_tree.column("unit", width=90, anchor="center")
        self.part_tree.column("cost", width=135, anchor="e")
        self.part_tree.column("sales_price", width=125, anchor="e")
        self.part_tree.bind("<Double-1>", self.open_selected_part_editor)
        self.refresh_parts()

    def open_part_editor(self, part_id=None):
        if part_id is not None and not self._can_perform("edit_inventory"):
            messagebox.showerror("Access Denied", "Your account is not authorized to edit existing inventory items.")
            return
        if getattr(self, "part_editor_window", None) is not None and self.part_editor_window.winfo_exists():
            self.part_editor_window.lift()
            return
        win = tk.Toplevel(self.root)
        self.part_editor_window = win
        win.title("Add Part Number" if part_id is None else "View / Update Part")
        self.fit_window(win, 760, 520, 680, 350)
        win.transient(self.root)
        form = ttk.LabelFrame(win, text="Part Information", padding=12)
        form.pack(fill="both", expand=True, padx=12, pady=12)
        fields = [("Part Code", "code"), ("Part Name", "name"), ("Unit", "unit"),
                  ("Quantity in Stock", "stock"), ("Reorder Level", "reorder")]
        self.part_entries = {}
        for i, (label, key) in enumerate(fields):
            r, col = divmod(i, 2)
            ttk.Label(form, text=label).grid(row=r*2, column=col, sticky="w", padx=6, pady=(4, 0))
            entry = ttk.Entry(form, width=32)
            entry.grid(row=r*2+1, column=col, sticky="ew", padx=6, pady=4)
            self.part_entries[key] = entry
        ttk.Label(form, text="Category").grid(row=6, column=0, sticky="w", padx=6)
        categories = self.get_inventory_categories()
        self.category = ttk.Combobox(form, values=categories, state="readonly", width=29)
        self.category.grid(row=7, column=0, sticky="ew", padx=6, pady=4)
        if categories: self.category.current(0)
        ttk.Label(form, text="Markup Type").grid(row=6, column=1, sticky="w", padx=6)
        self.part_markup_mode = ttk.Combobox(form, values=["Use Global Markup", "Individual Markup", "Manual"], state="readonly", width=29)
        self.part_markup_mode.grid(row=7, column=1, sticky="ew", padx=6, pady=4)
        self.part_markup_mode.set("Use Global Markup")
        ttk.Label(form, text="Individual Markup (%)").grid(row=8, column=0, sticky="w", padx=6)
        self.part_markup_percent = ttk.Entry(form, width=32)
        self.part_markup_percent.grid(row=9, column=0, sticky="ew", padx=6, pady=4)
        ttk.Label(form, text="Manual Selling Price (PHP)").grid(row=8, column=1, sticky="w", padx=6)
        self.part_manual_price = ttk.Entry(form, width=32)
        self.part_manual_price.grid(row=9, column=1, sticky="ew", padx=6, pady=4)
        ttk.Label(form, text="Manual Price uses the exact selling price entered and does not calculate a markup percentage. Unit cost is entered during Parts Received.", foreground="#3B6D91", wraplength=800).grid(row=10, column=0, columnspan=2, sticky="w", padx=6, pady=6)
        self.editing_part_id = part_id

        if part_id is not None:
            try:
                result = api_request(
                    f"/inventory/{part_id}",
                    token=self.api_token
                )
                part = result.get("part")

                if not part:
                    raise RuntimeError("This part no longer exists.")

            except Exception as err:
                win.destroy()
                messagebox.showerror("Inventory Error", str(err))
                return

            for key in ("code", "name", "unit", "stock"):
                value = part.get(key)
                self.part_entries[key].insert(
                    0, str(value if value is not None else "")
                )

            self.part_entries["reorder"].insert(
                0, str(part.get("reorder_level", 0))
            )

            self.category.set(part.get("category") or "")

            if part.get("pricing_mode") == "manual":
                self.part_markup_mode.set("Manual")
            else:
                self.part_markup_mode.set(
                    "Individual Markup"
                    if part.get("markup_mode") == "individual"
                    else "Use Global Markup"
                )

            if part.get("markup_percent") is not None:
                self.part_markup_percent.insert(
                    0, str(part["markup_percent"])
                )

            if part.get("selling_price") is not None:
                self.part_manual_price.insert(
                    0, str(part["selling_price"])
                )

        buttons.grid(row=11, column=0, columnspan=2, pady=10)
        if part_id is None:
            ttk.Button(buttons, text="Save Part", command=self.add_part).pack(side="left", padx=5)
        else:
            ttk.Button(buttons, text="Update Part", command=self.update_part).pack(side="left", padx=5)
        ttk.Button(buttons, text="Close", command=win.destroy).pack(side="left", padx=5)
        form.columnconfigure(0, weight=1); form.columnconfigure(1, weight=1)

    def open_selected_part_editor(self, event=None):
        selected = self.part_tree.selection()
        if not selected: return
        values = self.part_tree.item(selected[0], "values")
        if values: self.open_part_editor(int(values[0]))

    def clear_part_form(self):
        self.editing_part_id = None
        for entry in self.part_entries.values():
            entry.delete(0, "end")
        self.category.current(0)
        self.part_markup_mode.set("Use Global Markup")
        self.part_markup_percent.delete(0, "end")
        self.part_manual_price.delete(0, "end")

    def _part_markup_values(self):
        selected = self.part_markup_mode.get()
        pricing_mode = "manual" if selected == "Manual" else "markup"
        mode = "individual" if selected == "Individual Markup" else "global"
        raw = self.part_markup_percent.get().strip()
        if mode == "individual" and pricing_mode == "markup":
            if not raw:
                raise ValueError("Enter an individual markup percentage for this item.")
            percent = float(raw)
            if not math.isfinite(percent) or percent < 0:
                raise ValueError("Markup percentage must be a valid non-negative number.")
        else:
            percent = None
        manual_raw = self.part_manual_price.get().strip()
        if pricing_mode == "manual":
            if not manual_raw:
                raise ValueError("Enter the manual selling price for this item.")
            manual_price = float(manual_raw)
            if not math.isfinite(manual_price) or manual_price < 0:
                raise ValueError("Manual selling price must be a valid non-negative number.")
        else:
            manual_price = 0.0
        return mode, percent, pricing_mode, manual_price

    def add_part(self):
        v = {key: entry.get().strip() for key, entry in self.part_entries.items()}
        try:
            if not v["code"] or not v["name"] or not v["unit"]:
                raise ValueError("Part code, part name, and unit are required.")

            stock = int(v["stock"] or 0)
            reorder = int(v["reorder"] or 0)

            if min(stock, reorder) < 0:
                raise ValueError("Numbers cannot be negative.")

            markup_mode, markup_percent, pricing_mode, manual_price = self._part_markup_values()

            api_request(
                "/inventory",
                method="POST",
                payload={
                    "code": v["code"],
                    "name": v["name"],
                    "category": self.category.get(),
                    "unit": v["unit"],
                    "stock": stock,
                    "reorder_level": reorder,
                    "markup_mode": markup_mode,
                    "markup_percent": markup_percent,
                    "pricing_mode": pricing_mode,
                    "selling_price": manual_price
                },
                token=self.api_token
            )

            self.refresh_parts()
            self.refresh_home()
            self.refresh_report_summary()

            if getattr(self, "part_editor_window", None) is not None and self.part_editor_window.winfo_exists():
                self.part_editor_window.destroy()

            messagebox.showinfo(
                "Saved",
                "Part added successfully. Record its unit cost under Parts Received."
            )

        except RuntimeError as e:
            if "already exists" in str(e).lower():
                messagebox.showerror("Duplicate", "That part code already exists.")
            else:
                messagebox.showerror("Inventory Error", str(e))

        except (ValueError, TypeError) as e:
            messagebox.showerror("Invalid input", str(e))

    def load_selected_part(self):
        selected = self.part_tree.selection()
        if not selected:
            messagebox.showwarning("Select Part", "Please select a part from the inventory list.")
            return
        values = self.part_tree.item(selected[0])["values"]
        self.editing_part_id = values[0]
        fields = {
            "code": values[1], "name": values[2], "unit": values[4],
            "stock": values[5], "reorder": values[6]
        }
        for key, value in fields.items():
            self.part_entries[key].delete(0, "end")
            self.part_entries[key].insert(0, str(value))
        self.category.set(values[3])
        mode = str(values[8]).lower()
        self.part_markup_mode.set("Individual Markup" if mode == "individual" else "Use Global Markup")
        self.part_markup_percent.delete(0, "end")

    def update_part(self):
        if not self._can_perform("edit_inventory"):
            messagebox.showerror("Access Denied", "Your account is not authorized to edit existing inventory items.")
            return

        if not self.editing_part_id:
            messagebox.showwarning("No Part Selected", "Load a part from the inventory list first.")
            return

        v = {key: entry.get().strip() for key, entry in self.part_entries.items()}

        try:
            if not v["code"] or not v["name"] or not v["unit"]:
                raise ValueError("Part code, part name, and unit are required.")

            stock = int(v["stock"] or 0)
            reorder = int(v["reorder"] or 0)

            if min(stock, reorder) < 0:
                raise ValueError("Numbers cannot be negative.")

            markup_mode, markup_percent, pricing_mode, manual_price = self._part_markup_values()

            api_request(
                f"/inventory/{self.editing_part_id}",
                method="PUT",
                payload={
                    "code": v["code"],
                    "name": v["name"],
                    "category": self.category.get(),
                    "unit": v["unit"],
                    "stock": stock,
                    "reorder_level": reorder,
                    "markup_mode": markup_mode,
                    "markup_percent": markup_percent,
                    "pricing_mode": pricing_mode,
                    "selling_price": manual_price
                },
                token=self.api_token
            )

            self.refresh_parts()
            self.refresh_home()
            self.refresh_report_summary()

            if getattr(self, "part_editor_window", None) is not None and self.part_editor_window.winfo_exists():
                self.part_editor_window.destroy()

            messagebox.showinfo("Updated", "Part information updated successfully.")

        except RuntimeError as e:
            if "already being used" in str(e).lower():
                messagebox.showerror("Duplicate Code", "That part code is already being used.")
            else:
                messagebox.showerror("Inventory Error", str(e))

        except (ValueError, TypeError) as e:
            messagebox.showerror("Invalid Input", str(e))


    def search_parts_local(self, event=None):
        if not hasattr(self, "part_tree"):
            return

        term = self.part_search.get().strip().casefold()
        rows = getattr(self, "_inventory_cache", [])

        self.clear_tree(self.part_tree)

        for part in rows:
            code = str(part.get("code", ""))
            name = str(part.get("name", ""))

            if term and term not in code.casefold() and term not in name.casefold():
                continue

            purchase_cost = float(part.get("cost") or 0)
            sales_price = float(part.get("selling_price") or 0)

            self.part_tree.insert(
                "",
                "end",
                values=(
                    part["id"],
                    code,
                    name,
                    part.get("stock", 0),
                    part.get("unit", ""),
                    f"{purchase_cost:,.2f}",
                    f"{sales_price:,.2f}"
                )
            )

    def refresh_parts(self):
        if not hasattr(self, "part_tree"):
            return

        try:
            result = api_request(
                "/inventory",
                token=self.api_token
            )

            self._inventory_cache = result.get("inventory", [])
            self.search_parts_local()

        except Exception as err:
            messagebox.showerror(
                "Inventory Error",
                str(err),
                parent=self.root
            )
    def delete_part(self):
        if not self._can_perform("delete_inventory"):
            messagebox.showerror("Access Denied", "Your account is not authorized to archive inventory items.")
            return

        selected = self.part_tree.selection()
        if not selected:
            messagebox.showwarning("Select Part", "Select a part to remove.")
            return

        values = self.part_tree.item(selected[0], "values")
        part_id, part_code, part_name = values[0], values[1], values[2]

        if not messagebox.askyesno(
            "Confirm Inventory Removal",
            f"Remove {part_code} - {part_name} from active inventory?\n\n"
            "This will archive the item, not erase it. Existing sales, "
            "receipts and stock history will be preserved."
        ):
            return

        try:
            api_request(
                f"/inventory/{part_id}",
                method="DELETE",
                token=self.api_token
            )

            self.clear_part_form()
            self.refresh_parts()
            self.refresh_home()
            self.refresh_report_summary()

            messagebox.showinfo(
                "Inventory Archived",
                "The item is now hidden from active inventory. Historical records remain available."
            )

        except RuntimeError as err:
            messagebox.showerror("Remove Failed", str(err))
    def schedule_part_order_search(self, event=None):
        pending = getattr(self, "part_order_search_after", None)
        if pending:
            try:
                self.root.after_cancel(pending)
            except tk.TclError:
                pass
        self.part_order_search_after = self.root.after(350, self.part_order_search)

    def part_order_search(self, event=None):
        widget = self.order_fields.get("Part ID")
        if not widget:
            return

        term = widget.get().strip().casefold()
        self._part_order_search_generation = getattr(
            self, "_part_order_search_generation", 0
        ) + 1
        generation = self._part_order_search_generation

        try:
            if not widget.winfo_exists():
                return
        except tk.TclError:
            return

        rows = getattr(self, "_inventory_cache", [])
        matches = []

        for row in rows:
            part_id = str(row.get("id", ""))
            code = str(row.get("code", ""))
            name = str(row.get("name", ""))

            if (
                not term
                or term in part_id.casefold()
                or term in code.casefold()
                or term in name.casefold()
            ):
                matches.append(f"{part_id} | {code} | {name}")
                if len(matches) >= 30:
                    break

        if generation != self._part_order_search_generation:
            return

        try:
            if widget.winfo_exists():
                widget.configure(values=matches)
                self.auto_post_combobox(widget)
        except tk.TclError:
            pass

    def schedule_supplier_name_search(self, event=None):
        pending = getattr(self, "supplier_name_search_after", None)
        if pending:
            try:
                self.root.after_cancel(pending)
            except tk.TclError:
                pass
        self.supplier_name_search_after = self.root.after(
            350, self.supplier_name_search
        )

    def supplier_name_search(self, event=None):
        widget = self.order_fields.get("Supplier")
        if not widget:
            return

        term = widget.get().strip().casefold()

        self._supplier_name_search_generation = getattr(
            self, "_supplier_name_search_generation", 0
        ) + 1
        generation = self._supplier_name_search_generation

        try:
            if not widget.winfo_exists():
                return
        except tk.TclError:
            return

        rows = getattr(self, "_supplier_cache", [])
        matches = [
            item.get("supplier_name", "")
            for item in rows
            if term in item.get("supplier_name", "").casefold()
        ][:30]

        if generation != self._supplier_name_search_generation:
            return

        try:
            if widget.winfo_exists():
                widget.configure(values=matches)
                self.auto_post_combobox(widget)
        except tk.TclError:
            pass

    def fill_order_supplier(self, event=None):
        name = self.order_fields["Supplier"].get().strip()
        if not getattr(self, "order_supplier_details", None):
            return

        row = next(
            (
                item for item in getattr(self, "_supplier_cache", [])
                if item.get("supplier_name", "").casefold() == name.casefold()
            ),
            {}
        )

        values = (
            row.get("supplier_code", ""),
            row.get("address", ""),
            row.get("phone_number", "")
        )

        try:
            for key, value in zip(("code", "address", "phone"), values):
                entry = self.order_supplier_details[key]
                entry.configure(state="normal")
                entry.delete(0, "end")
                entry.insert(0, value or "")
                entry.configure(state="readonly")
        except (tk.TclError, KeyError, TypeError) as err:
            messagebox.showerror("Supplier Details Error", str(err))

    def build_orders(self):
        ttk.Label(self.orders, text="Parts Ordered", font=("Arial", 17, "bold")).pack(anchor="w")
        ttk.Label(self.orders, text="This screen shows each P.O. and its current status. Open a P.O. to view its items.").pack(anchor="w", pady=5)
        actions = ttk.Frame(self.orders); actions.pack(fill="x", pady=6)
        ttk.Button(actions, text="Create New P.O.", command=self.open_create_po_window).pack(side="left", padx=4)
        ttk.Button(actions, text="View Selected P.O.", command=self.view_selected_po).pack(side="left", padx=4)
        ttk.Label(actions, text="Filter Status:").pack(side="left", padx=(12, 3))
        self.po_status_filter = ttk.Combobox(actions, width=22, state="readonly", values=("All", "Complete", "Partial", "Sent / Pending", "Confirmed - Not Sent", "Unconfirmed Draft"))
        self.po_status_filter.set("All")
        self.po_status_filter.pack(side="left", padx=3)
        self.po_status_filter.bind("<<ComboboxSelected>>", lambda e: self.refresh_orders())
        ttk.Button(actions, text="Apply Filter", command=self.refresh_orders).pack(side="left", padx=3)
        self.order_tree = self.make_tree(self.orders,
            ("po", "supplier", "items", "ordered", "received", "balance", "orderdate", "expected", "status"),
            ("P.O. Number", "Supplier", "Item Lines", "Total Ordered", "Total Received", "Total Balance", "Order Date", "Expected Date", "Status"))
        self.order_tree.bind("<Double-1>", lambda e: self.view_selected_po())
        self.order_item_tree = None
        self.po_window = None
        self.order_fields = {}
        self.order_supplier_details = {}
        self.refresh_orders()

    def open_create_po_window(self, po=None):
        if self.po_window is not None and self.po_window.winfo_exists():
            self.po_window.lift()
            return
        win = tk.Toplevel(self.root)
        self.po_window = win
        win.title("Create / Edit Purchase Order")
        self.fit_window(win, 1120, 760, 900, 560)
        ttk.Label(win, text="Purchase Order", font=("Arial", 16, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        form = ttk.LabelFrame(win, text="P.O. Information and Item Entry", padding=6)
        form.pack(fill="x", padx=10, pady=4)
        self.order_fields = {}
        self.editing_order_id = None
        fields = ["PO Number", "Part ID", "Supplier", "Quantity Ordered", "Unit Cost (PHP, VAT Inclusive)", "Order Date (YYYY-MM-DD)", "Expected Date (YYYY-MM-DD)"]
        for i, label in enumerate(fields):
            r, col = divmod(i, 2)
            ttk.Label(form, text="Part ID / Item Name" if label == "Part ID" else label).grid(row=r*2, column=col, sticky="w", padx=5)
            if label == "Supplier":
                e = ttk.Combobox(form, width=22)
                e.bind("<KeyRelease>", self.schedule_supplier_name_search)
                e.bind("<<ComboboxSelected>>", self.fill_order_supplier)
                e.bind("<FocusOut>", self.fill_order_supplier)
            elif label == "Part ID":
                e = ttk.Combobox(form, width=24)
                e.bind("<KeyRelease>", self.schedule_part_order_search)
            else:
                e = ttk.Entry(form, width=22)
            e.grid(row=r*2+1, column=col, padx=5, pady=4, sticky="ew")
            self.order_fields[label] = e
            if label == "PO Number" and po:
                e.insert(0, po)
                e.configure(state="readonly")
            if label == "Unit Cost (PHP, VAT Inclusive)":
                e.insert(0, "0")
            if label == "Order Date (YYYY-MM-DD)":
                e.insert(0, date.today().isoformat())
            if label == "Expected Date (YYYY-MM-DD)":
                d=date.today(); year=d.year+(d.month//12); month=(d.month%12)+1
                e.insert(0,date(year,month,min(d.day,calendar.monthrange(year,month)[1])).isoformat())
        ttk.Label(form, text="Order Purpose").grid(row=8, column=0, sticky="w", padx=5)
        self.order_type_combo = ttk.Combobox(form, width=22, state="readonly", values=["Replenishment", "Customer Order"])
        self.order_type_combo.grid(row=9, column=0, padx=5, pady=4, sticky="ew")
        self.order_type_combo.set("Replenishment")

        ttk.Label(form, text="Customer (for Customer Order)").grid(row=8, column=1, sticky="w", padx=5)
        self.order_customer_options = {}
        self.order_customer_combo = ttk.Combobox(form, width=35, state="disabled", values=[])
        self.order_customer_combo.grid(row=9, column=1, padx=5, pady=4, sticky="ew")
        saved_customer_id = None

        def apply_po_suppliers(result):
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return
            if isinstance(result, Exception):
                messagebox.showerror("Supplier List", f"Unable to load suppliers: {result}")
                return
            rows = result.get("suppliers", []) if isinstance(result, dict) else []
            self._supplier_cache = rows
            values = [item.get("supplier_name", "") for item in rows]
            combo = self.order_fields.get("Supplier")
            if combo and combo.winfo_exists():
                combo.configure(values=values)

        def apply_po_customers(result):
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return
            if isinstance(result, Exception):
                messagebox.showerror("Customer List", f"Unable to load registered customers: {result}")
                return
            rows = result.get("customers", []) if isinstance(result, dict) else []
            self.order_customer_options = {}
            values = []
            for customer in rows:
                display = f"{customer['id']} | {customer.get('customer_code') or ''} | {customer.get('customer_name') or ''}"
                self.order_customer_options[display] = customer["id"]
                values.append(display)
            self.order_customer_combo.configure(values=values)
            if saved_customer_id is not None:
                for display, customer_value in self.order_customer_options.items():
                    if customer_value == saved_customer_id:
                        self.order_customer_combo.set(display)
                        break


        def toggle_order_customer(event=None):
            if self.order_type_combo.get() == "Customer Order":
                self.order_customer_combo.configure(state="readonly")
            else:
                self.order_customer_combo.set("")
                self.order_customer_combo.configure(state="disabled")

        self.order_type_combo.bind("<<ComboboxSelected>>", toggle_order_customer)
        for col in range(2): form.columnconfigure(col, weight=1)
        if po:
            with connect() as c:
                saved = c.execute("SELECT supplier,order_date,expected_date,COALESCE(order_type,'Replenishment'),customer_id FROM orders WHERE po=%s ORDER BY id LIMIT 1", (po,)).fetchone()
            if saved:
                self.order_fields["Supplier"].set(saved[0] or "")
                self.order_type_combo.set(saved[3] or "Replenishment")
                self.order_customer_combo.set("")
                if (saved[3] or "Replenishment") == "Customer Order":
                    self.order_customer_combo.configure(state="readonly")
                    saved_customer_id = saved[4]
                else:
                    self.order_customer_combo.configure(state="disabled")
                for key, value in (("Order Date (YYYY-MM-DD)", saved[1]), ("Expected Date (YYYY-MM-DD)", saved[2])):
                    self.order_fields[key].delete(0, "end")
                    self.order_fields[key].insert(0, str(value or ""))
        actions=ttk.Frame(form)
        actions.grid(row=10,column=0,columnspan=2,sticky="w",pady=5)
        self.po_add_item_button = ttk.Button(actions,text="Add Item",command=self.add_order)
        self.po_add_item_button.pack(side="left",padx=4)
        ttk.Button(actions,text="Edit Order",command=self.load_order_for_edit).pack(side="left",padx=4)
        ttk.Button(actions,text="Remove Item",command=self.delete_order_item).pack(side="left",padx=4)
        self.order_supplier_details = {}
        ttk.Label(win,text="Use Add Item to add a new line. Select a line and choose Edit Order to load it, then Add Item to save the changes.").pack(anchor="w",padx=12,pady=4)
        # Reserve a fixed footer BEFORE packing the expanding item table. If the
        # tree is packed first, it can consume the available height and push
        # Create / Send / Cancel below the visible screen on smaller monitors.
        bottom=ttk.Frame(win)
        bottom.pack(side="bottom",fill="x",padx=10,pady=8)
        self.po_create_button=ttk.Button(bottom,text="Create",command=self.confirm_purchase_order)
        self.po_create_button.pack(side="left",padx=4)
        self.po_send_button=ttk.Button(bottom,text="Send",command=self.send_current_purchase_order, state="disabled")
        self.po_send_button.pack(side="left",padx=4)
        if po:
            with connect() as c:
                state=c.execute("SELECT MIN(confirmed),MAX(sent) FROM orders WHERE po=%s",(po,)).fetchone()
            if state and state[0]:
                self.po_create_button.configure(state="disabled")
                if not state[1]: self.po_send_button.configure(state="normal")
            if state and state[1]:
                self.po_create_button.configure(state="disabled")
                self.po_send_button.configure(state="disabled")
        ttk.Button(bottom,text="Cancel",command=self.cancel_po_item_entry).pack(side="right",padx=4)
        self.order_item_tree=self.make_tree(win,("id","part_code","part","qty","received","balance","cost","supplier","status"),("Order ID","Part Code","Part Name","Ordered","Received","Balance","Unit Cost","Supplier","Status"))
        win.protocol("WM_DELETE_WINDOW",self.cancel_po_window)

        def apply_po_inventory(result):
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return

            if isinstance(result, Exception):
                messagebox.showerror("Part List", f"Unable to load parts: {result}")
                return

            self._inventory_cache = (
                result.get("inventory", [])
                if isinstance(result, dict) else []
            )
            self.part_order_search()

        if not getattr(self, "_inventory_cache", None):
            self._run_po_async(
                lambda: api_request("/inventory", token=self.api_token),
                apply_po_inventory
            )

        self._po_window_refresh()
        self._run_po_async(
            lambda: api_request("/suppliers", token=self.api_token),
            apply_po_suppliers
        )
        self._run_po_async(
            lambda: api_request("/orders/customers", token=self.api_token),
            apply_po_customers
        )
    def view_selected_po(self):
        sel=self.order_tree.selection()
        if not sel: messagebox.showwarning("Select P.O.","Select a P.O. number first."); return
        po=self.order_tree.item(sel[0],"values")[0]
        with connect() as c:
            rows=c.execute("SELECT o.id,p.code,p.name,o.qty_ordered,o.qty_received,o.qty_ordered-o.qty_received,COALESCE(o.unit_cost,0),o.supplier,CASE WHEN o.sent=1 THEN 'Sent' WHEN o.confirmed=1 THEN 'Confirmed - Not Sent' ELSE 'Unconfirmed Draft' END FROM orders o JOIN parts p ON p.id=o.part_id WHERE o.po=%s ORDER BY o.id",(po,)).fetchall()
            state=c.execute("SELECT MIN(confirmed),MAX(sent) FROM orders WHERE po=%s",(po,)).fetchone()
        win=tk.Toplevel(self.root); win.title(f"P.O. {po} - Items"); self.fit_window(win, 900, 480, 820, 400)
        ttk.Label(win,text=f"Purchase Order: {po}",font=("Arial",15,"bold")).pack(anchor="w",padx=10,pady=8)
        vat_rate=float(self.get_setting("vat_percent", "12") or 0)
        factor=1+vat_rate/100
        total_with_vat=0.0
        total_without_vat=0.0
        for row in rows:
            qty=float(row[3] or 0); unit_inc=float(row[6] or 0); unit_ex=unit_inc/factor if factor else unit_inc; unit_vat=unit_inc-unit_ex
            line_inc=qty*unit_inc; line_ex=qty*unit_ex; line_vat=qty*unit_vat
            total_with_vat+=line_inc; total_without_vat+=line_ex
        vat_amount=total_with_vat-total_without_vat
        tree=self.make_tree(win,("id","code","name","ordered","received","balance","unit_ex","unit_vat","unit_inc","line_ex","line_vat","line_inc","supplier","status"),("Order ID","Part Code","Part Name","Ordered","Received","Balance","Unit Price Ex VAT","Unit VAT","Unit Price Inc VAT","Line Ex VAT","Line VAT","Line Inc VAT","Supplier","Status"))
        for row in rows:
            qty=float(row[3] or 0); unit_inc=float(row[6] or 0); unit_ex=unit_inc/factor if factor else unit_inc; unit_vat=unit_inc-unit_ex
            values=tuple(row[:6])+(f"PHP {unit_ex:,.2f}",f"PHP {unit_vat:,.2f}",f"PHP {unit_inc:,.2f}",f"PHP {qty*unit_ex:,.2f}",f"PHP {qty*unit_vat:,.2f}",f"PHP {qty*unit_inc:,.2f}")+tuple(row[7:])
            tree.insert("","end",values=values)
        try:
            summary=ttk.Frame(win); summary.pack(fill="x",padx=10,pady=4)
            ttk.Label(summary,text=f"Total Without VAT: PHP {total_without_vat:,.2f}").pack(anchor="e")
            ttk.Label(summary,text=f"VAT ({vat_rate:g}%): PHP {vat_amount:,.2f}").pack(anchor="e")
            ttk.Label(summary,text=f"Total With VAT: PHP {total_with_vat:,.2f}",font=("Arial",10,"bold")).pack(anchor="e")
        except (TypeError,ValueError,ZeroDivisionError) as exc:
            messagebox.showerror("P.O. VAT Summary",f"Could not calculate VAT breakdown: {exc}")
        actions=ttk.Frame(win); actions.pack(fill="x",padx=10,pady=8)
        is_confirmed=bool(state and state[0]); is_sent=bool(state and state[1])
        if is_sent:
            ttk.Label(actions,text="This P.O. has been SENT. Editing is locked and it is available in Receiving.").pack(side="left",padx=5)
            if self._can_perform("unsend_purchase_orders"):
                ttk.Button(actions,text="Unsend P.O.",command=lambda:self.unsend_purchase_order(po)).pack(side="left",padx=4)
            ttk.Button(actions,text="Print P.O.",command=lambda:self.print_purchase_order(po)).pack(side="left",padx=4)
        elif is_confirmed:
            ttk.Button(actions,text="Edit P.O.",command=lambda:(win.destroy(),self.open_create_po_window(po))).pack(side="left",padx=4)
            ttk.Button(actions,text="Send P.O.",command=lambda:self.send_purchase_order(po)).pack(side="left",padx=4)
        else:
            ttk.Label(actions,text="This P.O. is an unfinished draft. Open it to continue ordering.").pack(side="left",padx=5)
            ttk.Button(actions,text="Continue Editing",command=lambda:(win.destroy(),self.open_create_po_window(po))).pack(side="left",padx=4)
            if self._can_perform("unsend_purchase_orders"):
                ttk.Button(actions,text="Delete Draft P.O.",command=lambda:(win.destroy(),self.delete_draft_purchase_order(po))).pack(side="left",padx=4)

    def save_draft_and_close(self):
        po = self.order_fields.get("PO Number").get().strip() if self.order_fields else ""
        with connect() as c:
            count = c.execute("SELECT COUNT(*) FROM orders WHERE po=%s", (po,)).fetchone()[0] if po else 0
        if not count:
            messagebox.showwarning("Empty P.O.", "Add at least one item before saving this P.O.")
            return
        if self.po_window is not None and self.po_window.winfo_exists():
            self.po_window.destroy()
        self.po_window = None
        self.order_item_tree = None
        self.editing_order_id = None
        self.refresh_orders()
    def cancel_po_item_entry(self):
        po = self.order_fields.get("PO Number").get().strip() if self.order_fields else ""
        with connect() as c:
            state = c.execute("SELECT MIN(confirmed), MAX(sent), COUNT(*) FROM orders WHERE po=%s", (po,)).fetchone() if po else (None, None, 0)
        count = state[2] if state else 0
        if count and (state[0] or state[1]):
            if not messagebox.askyesno(
                "Close Purchase Order",
                f"P.O. {po} has already been created.\n\nClose this window? The saved P.O. will remain unchanged."
            ):
                return
        elif count:
            answer = messagebox.askyesnocancel(
                "Cancel Purchase Order",
                "Do you want to save this P.O. as a draft before closing?\n\n"
                "Yes = Save Draft and Close\nNo = Discard this unsent P.O. and Close\nCancel = Keep editing"
            )
            if answer is None:
                return
            if answer:
                self.save_draft_and_close()
                return
            with connect() as c:
                c.execute("DELETE FROM orders WHERE po=%s AND confirmed=0 AND sent=0", (po,))
        if self.po_window is not None and self.po_window.winfo_exists():
            self.po_window.destroy()
        self.po_window = None
        self.order_item_tree = None
        self.po_create_button = None
        self.po_send_button = None
        self.editing_order_id = None
        self.refresh_orders()

    def delete_draft_purchase_order(self, po):
        if not self._can_perform("unsend_purchase_orders"):
            messagebox.showerror("Permission Denied", "You do not have permission to unsend or delete Purchase Orders.")
            return
        if not messagebox.askyesno("Delete Draft P.O.", f"Delete unconfirmed P.O. {po} and all its items?\n\nThe P.O. number will become available for reuse."):
            return
        try:
            result = api_request(
                f"/orders/{urllib.parse.quote(str(po), safe='')}",
                method="DELETE",
                token=self.api_token
            )
            if self.po_window is not None and self.po_window.winfo_exists():
                current = self.order_fields.get("PO Number").get().strip() if self.order_fields else ""
                if current == po:
                    self.po_window.destroy()
                    self.po_window = None
                    self.order_item_tree = None
            self.refresh_orders()
            self.refresh_receipts()
            messagebox.showinfo("Draft Deleted", result.get("message", f"P.O. {po} was deleted."))
        except RuntimeError as e:
            messagebox.showerror("Delete P.O.", str(e))

    def cancel_po_window(self):
        self.cancel_po_item_entry()
    def send_purchase_order(self, po):
        try:
            with connect() as c:
                row=c.execute("SELECT MIN(confirmed),MAX(sent),COUNT(*) FROM orders WHERE po=%s",(po,)).fetchone()
                if not row or row[2]==0: raise ValueError("This P.O. has no items.")
                if not row[0]: raise ValueError("Confirm the P.O. before sending it.")
                if row[1]: raise ValueError("This P.O. has already been sent.")
                if not messagebox.askyesno("Send Purchase Order",f"Send P.O. {po}?\n\nAfter sending, it cannot be edited and will become available in Receiving."): return False
                c.execute("UPDATE orders SET sent=1 WHERE po=%s",(po,))
            self.refresh_orders(); self.refresh_receipts()
            messagebox.showinfo("P.O. Sent",f"P.O. {po} is now sent, locked, and available in Receiving.")
            return True
        except (ValueError,psycopg.Error) as e: messagebox.showerror("Send P.O.",str(e)); return False

    def unsend_purchase_order(self, po):
        if not messagebox.askyesno(
            "Unsend Purchase Order",
            f"Unsend P.O. {po}? It will become editable again and will no longer be available in Receiving."
        ):
            return False
        try:
            result = api_request(
                f"/orders/{urllib.parse.quote(str(po), safe='')}/unsend",
                method="POST",
                token=self.api_token
            )
            self.refresh_orders()
            self.refresh_receipts()
            messagebox.showinfo(
                "P.O. Unsent",
                result.get("message", f"P.O. {po} has been unsent.")
            )
            return True
        except RuntimeError as e:
            messagebox.showerror("Unsend P.O.", str(e))
            return False

    def print_purchase_order(self, po):
        with connect() as c:
            rows=c.execute("SELECT o.po,COALESCE(o.supplier,''),COALESCE(o.supplier_code,''),COALESCE(o.supplier_address,''),COALESCE(o.supplier_phone,''),COALESCE(o.order_date::text,''),COALESCE(o.expected_date::text,''),p.code,p.name,o.qty_ordered,COALESCE(o.unit_cost,0) FROM orders o JOIN parts p ON p.id=o.part_id WHERE o.po=%s ORDER BY o.id",(po,)).fetchall()
        if not rows: messagebox.showerror("P.O. Not Found",f"No items found for P.O. {po}."); return
        first=rows[0]
        vat_rate=float(self.get_setting("vat_percent", "12") or 0)
        factor=1+vat_rate/100
        total_with_vat=sum(float(r[9] or 0)*float(r[10] or 0) for r in rows)
        total_without_vat=total_with_vat/factor if factor else total_with_vat
        vat_amount=total_with_vat-total_without_vat
        header=[("P.O. Number",first[0]),("Supplier",first[1]),("Supplier Code",first[2]),("Supplier Address",first[3]),("Supplier Phone",first[4]),("Order Date",first[5]),("Expected Date",first[6])]
        items=[]
        for r in rows:
            qty=float(r[9] or 0)
            unit_inc=float(r[10] or 0)
            unit_ex=unit_inc/factor if factor else unit_inc
            unit_vat=unit_inc-unit_ex
            items.append((r[7],r[8],qty,f"PHP {unit_ex:,.2f}",f"PHP {unit_vat:,.2f}",f"PHP {unit_inc:,.2f}",f"PHP {qty*unit_ex:,.2f}",f"PHP {qty*unit_vat:,.2f}",f"PHP {qty*unit_inc:,.2f}"))
        summary=[("Total Purchased Without VAT",f"PHP {total_without_vat:,.2f}"),(f"Total VAT ({vat_rate:g}%)",f"PHP {vat_amount:,.2f}"),("Total Purchased With VAT",f"PHP {total_with_vat:,.2f}")]
        self._open_printable_html(f"Purchase Order {po}",header,items,("Part Code","Part Name","Qty Ordered","Unit Price Ex VAT","Unit VAT","Unit Price Inc VAT","Line Ex VAT","Line VAT","Line Inc VAT"),summary_rows=summary)

    def _po_window_refresh(self):
        if self.order_item_tree is None or not self.order_item_tree.winfo_exists(): return
        self.clear_tree(self.order_item_tree)
        po=self.order_fields.get("PO Number").get().strip() if self.order_fields else ""
        if not po: return
        with connect() as c:
            rows=c.execute("SELECT o.id,p.code,p.name,o.qty_ordered,o.qty_received,o.qty_ordered-o.qty_received,COALESCE(o.unit_cost,0),o.supplier,CASE WHEN o.confirmed=0 THEN 'Unconfirmed' WHEN o.qty_received=0 THEN 'Confirmed / Pending' WHEN o.qty_received<o.qty_ordered THEN 'Partial' ELSE 'Complete' END FROM orders o JOIN parts p ON p.id=o.part_id WHERE o.po=%s ORDER BY o.id",(po,)).fetchall()
        for row in rows: self.order_item_tree.insert("","end",values=row)

    def _order_form_values(self):
        f={k:e.get().strip() for k,e in self.order_fields.items()}
        if not f["PO Number"] or not f["Part ID"]:
            raise ValueError("P.O. number and Part ID are required.")
        try:
            pid=int(f["Part ID"].split(" | ",1)[0].strip())
            qty=int(f["Quantity Ordered"])
            unit_cost=float(f.get("Unit Cost (PHP, VAT Inclusive)","0") or 0)
        except ValueError:
            raise ValueError("Select a part from the search list and enter a valid quantity and unit cost.")
        if qty<=0 or unit_cost<0 or not math.isfinite(unit_cost):
            raise ValueError("Quantity must be greater than zero and unit cost must be valid and non-negative.")
        for key in ("Order Date (YYYY-MM-DD)","Expected Date (YYYY-MM-DD)"):
            if f[key]: datetime.strptime(f[key],"%Y-%m-%d")
        if not f.get("Supplier"):
            raise ValueError("Select a registered supplier.")
        order_type=self.order_type_combo.get().strip()
        if order_type not in ("Replenishment","Customer Order"):
            raise ValueError("Select an order purpose.")
        customer_id=None
        if order_type=="Customer Order":
            selected=self.order_customer_combo.get().strip()
            if not selected or selected not in self.order_customer_options:
                raise ValueError("Select a registered customer for this Customer Order.")
            customer_id=self.order_customer_options[selected]
        return f,pid,qty,unit_cost,order_type,customer_id

    def add_order(self):
        if getattr(self, "_po_item_saving", False):
            return
        try:
            f, pid, qty, unit_cost, order_type, customer_id = self._order_form_values()
            order_date_value = date.fromisoformat(f["Order Date (YYYY-MM-DD)"]).isoformat() if f["Order Date (YYYY-MM-DD)"] else date.today().isoformat()
            expected_date_value = date.fromisoformat(f["Expected Date (YYYY-MM-DD)"]).isoformat() if f["Expected Date (YYYY-MM-DD)"] else None
            payload = {
                "po": f["PO Number"],
                "part_id": pid,
                "supplier": f["Supplier"],
                "qty_ordered": qty,
                "unit_cost": unit_cost,
                "order_date": order_date_value,
                "expected_date": expected_date_value,
                "order_type": order_type,
                "customer_id": customer_id,
            }
            po = f["PO Number"]
            editing_id = self.editing_order_id
            token = self.api_token
            win = self.po_window
            self._po_item_saving = True
            if hasattr(self, "po_add_item_button"):
                self.po_add_item_button.configure(state="disabled")

            def save_and_load():
                if editing_id is not None:
                    api_request(f"/orders/items/{editing_id}", method="PUT", payload=payload, token=token)
                else:
                    api_request("/orders", method="POST", payload=payload, token=token)
                with connect() as c:
                    order_rows = c.execute("""
                        SELECT o.po, COALESCE(MAX(o.supplier), ''), COUNT(*),
                               SUM(o.qty_ordered), SUM(o.qty_received),
                               SUM(o.qty_ordered-o.qty_received), MIN(o.order_date),
                               MAX(o.expected_date),
                               CASE WHEN MIN(o.confirmed)=0 THEN 'Unconfirmed Draft'
                                    WHEN MAX(o.sent)=0 THEN 'Confirmed - Not Sent'
                                    WHEN SUM(o.qty_received)=0 THEN 'Sent / Pending'
                                    WHEN SUM(o.qty_received)<SUM(o.qty_ordered) THEN 'Partial'
                                    ELSE 'Complete' END
                        FROM orders o GROUP BY o.po ORDER BY MAX(o.id) DESC
                    """).fetchall()
                    item_rows = c.execute("""
                        SELECT o.id, p.code, p.name, o.qty_ordered, o.qty_received,
                               o.qty_ordered-o.qty_received, COALESCE(o.unit_cost,0),
                               o.supplier,
                               CASE WHEN o.confirmed=0 THEN 'Unconfirmed'
                                    WHEN o.qty_received=0 THEN 'Confirmed / Pending'
                                    WHEN o.qty_received<o.qty_ordered THEN 'Partial'
                                    ELSE 'Complete' END
                        FROM orders o JOIN parts p ON p.id=o.part_id
                        WHERE o.po=%s ORDER BY o.id
                    """, (po,)).fetchall()
                return order_rows, item_rows

            def save_finished(result):
                self._po_item_saving = False
                if hasattr(self, "po_add_item_button"):
                    try:
                        self.po_add_item_button.configure(state="normal")
                    except tk.TclError:
                        pass
                if isinstance(result, Exception):
                    try:
                        if win is not None and win.winfo_exists():
                            messagebox.showerror("P.O. Item", str(result), parent=win)
                        else:
                            messagebox.showerror("P.O. Item", str(result), parent=self.root)
                    except tk.TclError:
                        pass
                    return
                order_rows, item_rows = result
                if editing_id is not None:
                    self.editing_order_id = None
                if hasattr(self, "order_tree") and self.order_tree.winfo_exists():
                    self.clear_tree(self.order_tree)
                    selected_status = self.po_status_filter.get() if hasattr(self, "po_status_filter") else "All"
                    for row in order_rows:
                        if selected_status == "All" or row[8] == selected_status:
                            self.order_tree.insert("", "end", values=row)
                try:
                    if win is not None and win.winfo_exists():
                        for key in ("Part ID", "Quantity Ordered"):
                            self.order_fields[key].delete(0, "end")
                        cost_field = self.order_fields["Unit Cost (PHP, VAT Inclusive)"]
                        cost_field.delete(0, "end")
                        cost_field.insert(0, "0")
                        if self.order_item_tree is not None and self.order_item_tree.winfo_exists():
                            self.clear_tree(self.order_item_tree)
                            for row in item_rows:
                                self.order_item_tree.insert("", "end", values=row)
                except tk.TclError:
                    pass
                self.refresh_home()

            self._run_po_async(save_and_load, save_finished)
        except (ValueError, TypeError, RuntimeError, psycopg.Error) as e:
            self._po_item_saving = False
            if hasattr(self, "po_add_item_button"):
                try:
                    self.po_add_item_button.configure(state="normal")
                except tk.TclError:
                    pass
            messagebox.showerror("P.O. Item", str(e))
    def _selected_order_id(self):
        tree = self.order_item_tree if self.order_item_tree is not None and self.order_item_tree.winfo_exists() else None
        sel=tree.selection() if tree is not None else ()
        if not sel: raise ValueError("Select a P.O. item row in the Create P.O. window first.")
        vals=tree.item(sel[0],"values")
        if not vals: raise ValueError("Select an item row, not a heading.")
        return int(vals[0])

    def load_order_for_edit(self):
        try:
            oid=self._selected_order_id()
            with connect() as c:
                row=c.execute("SELECT o.po,o.part_id,p.code,p.name,o.supplier,o.qty_ordered,o.unit_cost,o.order_date,o.expected_date,o.sent,COALESCE(o.order_type,'Replenishment'),o.customer_id FROM orders o JOIN parts p ON p.id=o.part_id WHERE o.id=%s",(oid,)).fetchone()
            if not row: raise ValueError("P.O. item not found.")
            po,pid,code,name,supplier,qty,cost,od,ed,sent,order_type,customer_id=row
            if sent: raise ValueError("Sent P.O.s cannot be edited.")
            vals={"PO Number":po,"Part ID":f"{pid} | {code} | {name}","Supplier":supplier,"Quantity Ordered":str(qty),"Unit Cost (PHP, VAT Inclusive)":str(float(cost or 0)),"Order Date (YYYY-MM-DD)":str(od or ""),"Expected Date (YYYY-MM-DD)":str(ed or "")}
            for k,v in vals.items():
                self.order_fields[k].delete(0,"end")
                self.order_fields[k].insert(0,v)
            self.fill_order_supplier()
            self.order_type_combo.set(order_type or "Replenishment")
            self.order_customer_combo.set("")
            if (order_type or "Replenishment") == "Customer Order":
                self.order_customer_combo.configure(state="readonly")
                for display, customer_value in self.order_customer_options.items():
                    if customer_value == customer_id:
                        self.order_customer_combo.set(display)
                        break
            else:
                self.order_customer_combo.configure(state="disabled")
            self.editing_order_id=oid
            messagebox.showinfo("Edit Order","The selected line is loaded. Change its details, then click Add Item to save the edit.")
        except (ValueError,TypeError) as e:
            messagebox.showerror("Edit Order",str(e))
    def update_order_item(self):
        return self.add_order()
    def delete_order_item(self):
        try:
            oid=self._selected_order_id()
            with connect() as c:
                row=c.execute("SELECT sent,qty_received FROM orders WHERE id=%s",(oid,)).fetchone()
                if not row: raise ValueError("Order item not found.")
                if row[0]: raise ValueError("Sent P.O.s cannot be changed.")
                if row[1]: raise ValueError("An item with receipts cannot be removed.")
                if not messagebox.askyesno("Remove Item","Remove this item from the unconfirmed P.O.?"): return
                c.execute("DELETE FROM orders WHERE id=%s",(oid,))
            self.refresh_orders(); self._po_window_refresh()
        except (ValueError,TypeError,psycopg.Error) as e: messagebox.showerror("Remove Item",str(e))

    def confirm_purchase_order(self):
        try:
            po=self.order_fields.get("PO Number").get().strip() if self.order_fields else ""
            if not po: raise ValueError("Enter the P.O. number in the Create P.O. window first.")
            with connect() as c:
                row=c.execute("SELECT MIN(confirmed),MAX(sent) FROM orders WHERE po=%s",(po,)).fetchone()
                if not row: raise ValueError(f"No items have been added to P.O. {po}.")
                if row[1]: raise ValueError(f"P.O. {po} has already been sent.")
                if row[0]: raise ValueError(f"P.O. {po} is already created. Click Send when you are ready.")
                count=c.execute("SELECT COUNT(*) FROM orders WHERE po=%s",(po,)).fetchone()[0]
                if not count: raise ValueError("This P.O. has no items.")
                if not messagebox.askokcancel("Create Purchase Order",f"Create P.O. {po} with {count} item line(s)?\n\nThis confirms the P.O. but does not send it to Receiving. Click Send when it is ready to be received."): return
                c.execute("UPDATE orders SET confirmed=1 WHERE po=%s",(po,))
            self.refresh_orders(); self._po_window_refresh()
            if getattr(self,"po_create_button",None) is not None:
                self.po_create_button.configure(state="disabled")
            if getattr(self,"po_send_button",None) is not None:
                self.po_send_button.configure(state="normal")
        except (ValueError,TypeError,psycopg.Error) as e: messagebox.showerror("Create P.O.",str(e))

    def send_current_purchase_order(self):
        po=self.order_fields.get("PO Number").get().strip() if self.order_fields else ""
        if not po:
            messagebox.showwarning("Send P.O.","P.O. number is missing.")
            return
        self.send_purchase_order(po)
        with connect() as c:
            sent=c.execute("SELECT MAX(sent) FROM orders WHERE po=%s",(po,)).fetchone()
        if sent and sent[0]:
            if self.po_window is not None and self.po_window.winfo_exists():
                self.po_window.destroy()
            self.po_window=None
            self.order_item_tree=None
            self.po_create_button=None
            self.po_send_button=None
            self.refresh_orders(); self.refresh_receipts()

    def refresh_orders(self):
        if not hasattr(self,"order_tree"): return
        self.clear_tree(self.order_tree)
        with connect() as c:
            rows=c.execute("""SELECT o.po,COALESCE(MAX(o.supplier),''),COUNT(*),SUM(o.qty_ordered),SUM(o.qty_received),SUM(o.qty_ordered-o.qty_received),MIN(o.order_date),MAX(o.expected_date),CASE WHEN MIN(o.confirmed)=0 THEN 'Unconfirmed Draft' WHEN MAX(o.sent)=0 THEN 'Confirmed - Not Sent' WHEN SUM(o.qty_received)=0 THEN 'Sent / Pending' WHEN SUM(o.qty_received)<SUM(o.qty_ordered) THEN 'Partial' ELSE 'Complete' END FROM orders o GROUP BY o.po ORDER BY MAX(o.id) DESC""").fetchall()
        selected_status = self.po_status_filter.get() if hasattr(self, "po_status_filter") else "All"
        for row in rows:
            if selected_status == "All" or row[8] == selected_status:
                self.order_tree.insert("","end",values=row)
        self._po_window_refresh()

    def build_receiving(self):
        ttk.Label(self.receiving,text="Parts Received",font=("Arial",17,"bold")).pack(anchor="w")
        ttk.Label(self.receiving,text="View sent purchase orders and their receiving progress. Double-click a P.O. to see all item and receipt details.").pack(anchor="w",pady=5)
        actions=ttk.Frame(self.receiving)
        actions.pack(fill="x",pady=6)
        ttk.Button(actions,text="Create Receiving",command=self.open_receive_po_window).pack(side="left",padx=4)
        ttk.Button(actions,text="View Selected P.O.",command=self.view_receiving_po_details).pack(side="left",padx=4)
        ttk.Button(actions,text="Print Last Receipt",command=self.print_last_receipt).pack(side="left",padx=4)
        self.last_receipt_id=None
        self.receipt_tree=self.make_tree(self.receiving,("po","supplier","lines","ordered","received","remaining","orderdate","expected","status"),("P.O. Number","Supplier","Item Lines","Qty Ordered","Qty Received","Qty Remaining","Order Date","Received Date","Status"))
        self.receipt_tree.bind("<Double-1>",lambda e:self.view_receiving_po_details())
        self.receipt_window=None
        self.receive_fields={}
        self.receive_item_tree=None
        self.refresh_receipts()

    def open_receive_po_window(self, po=None):
        if self.receipt_window is not None and self.receipt_window.winfo_exists():
            self.receipt_window.lift()
            if po:
                self.receive_po_entry.delete(0,"end")
                self.receive_po_entry.insert(0,po)
                self.load_receiving_po()
            return
        win=tk.Toplevel(self.root)
        self.receipt_window=win
        win.title("Receive Purchase Order")
        self.fit_window(win, 1050, 680, 900, 560)
        ttk.Label(win,text="Receive Purchase Order",font=("Arial",16,"bold")).pack(anchor="w",padx=12,pady=10)
        lookup=ttk.LabelFrame(win,text="Find Sent P.O.",padding=10)
        lookup.pack(fill="x",padx=10,pady=5)
        ttk.Label(lookup,text="P.O. Number").pack(side="left",padx=5)
        self.receive_po_entry=ttk.Entry(lookup,width=28)
        self.receive_po_entry.pack(side="left",padx=5)
        ttk.Button(lookup,text="Load P.O.",command=self.load_receiving_po).pack(side="left",padx=5)
        ttk.Label(lookup,text="Invoice Number *").pack(side="left",padx=(16,5))
        self.receive_invoice_entry=ttk.Entry(lookup,width=24)
        self.receive_invoice_entry.pack(side="left",padx=5)
        self.receive_po_entry.bind("<Return>",lambda e:self.load_receiving_po())
        self.receive_po_info=ttk.Label(win,text="Enter a sent P.O. number and invoice number to receive items.",font=("Arial",10))
        self.receive_po_info.pack(anchor="w",padx=14,pady=6)

        # Scrollable list: one quantity field for every item on this P.O.
        lines_box=ttk.LabelFrame(win,text="All Items on This P.O. - enter the quantity that actually arrived",padding=6)
        lines_box.pack(fill="both",expand=True,padx=10,pady=6)
        canvas=tk.Canvas(lines_box,highlightthickness=0)
        scroll=ttk.Scrollbar(lines_box,orient="vertical",command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left",fill="both",expand=True)
        scroll.pack(side="right",fill="y")
        self.receive_lines_frame=ttk.Frame(canvas)
        canvas_window=canvas.create_window((0,0),window=self.receive_lines_frame,anchor="nw")
        self.receive_lines_frame.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(canvas_window,width=e.width))
        headers=("Part Code / Name","Qty Ordered","Already Received","Remaining","Unit Cost","Qty Arrived Now")
        for col,label in enumerate(headers):
            ttk.Label(self.receive_lines_frame,text=label,font=("Arial",9,"bold")).grid(row=0,column=col,sticky="w",padx=5,pady=4)
        self.receive_qty_entries={}
        actions=ttk.Frame(win); actions.pack(fill="x",padx=12,pady=8)
        ttk.Button(actions,text="Receive All Entered Quantities",command=self.add_receipt_all).pack(side="left",padx=4)
        ttk.Label(actions,text="Leave a quantity blank or enter 0 to skip that item.").pack(side="left",padx=8)
        ttk.Button(actions,text="Close",command=win.destroy).pack(side="right",padx=4)
        self.receive_item_tree=None
        if po:
            self.receive_po_entry.insert(0,po)
            self.load_receiving_po()

    def load_receiving_po(self):
        if not self.receipt_window or not self.receipt_window.winfo_exists():
            return
        po=self.receive_po_entry.get().strip()
        if not po:
            return
        with connect() as c:
            header=c.execute("SELECT MAX(supplier),MIN(order_date),MAX(expected_date),MIN(confirmed),MAX(sent),COUNT(*) FROM orders WHERE po=%s",(po,)).fetchone()
            rows=c.execute("SELECT o.id,p.code,p.name,o.qty_ordered,o.qty_received,o.qty_ordered-o.qty_received,COALESCE(o.unit_cost,0) FROM orders o JOIN parts p ON p.id=o.part_id WHERE o.po=%s ORDER BY o.id",(po,)).fetchall()
        for child in self.receive_lines_frame.winfo_children():
            if int(child.grid_info().get("row",0)) > 0:
                child.destroy()
        self.receive_qty_entries={}
        if not rows or not header or not header[4]:
            self.receive_po_info.config(text=f"P.O. {po} was not found or has not been sent. Only sent P.O.s can be received.")
            return
        supplier,order_date,expected,confirmed,sent,count=header
        self.receive_po_info.config(text=f"P.O. {po} | Supplier: {supplier or '-'} | Order Date: {order_date or '-'} | Expected: {expected or '-'}")
        for index,row in enumerate(rows,start=1):
            oid,code,name,ordered,received,remaining,cost=row
            ttk.Label(self.receive_lines_frame,text=f"{code} - {name}",wraplength=260).grid(row=index,column=0,sticky="w",padx=5,pady=4)
            for col,value in enumerate((ordered,received,remaining,f"PHP {float(cost or 0):,.2f}"),start=1):
                ttk.Label(self.receive_lines_frame,text=str(value)).grid(row=index,column=col,sticky="w",padx=8,pady=4)
            qty_entry=ttk.Entry(self.receive_lines_frame,width=14)
            qty_entry.grid(row=index,column=5,sticky="w",padx=8,pady=4)
            if int(remaining)>0:
                qty_entry.insert(0,str(remaining))
            else:
                qty_entry.insert(0,"0")
                qty_entry.configure(state="disabled")
            self.receive_qty_entries[int(oid)]=qty_entry
        for col,width in enumerate((280,100,120,100,120,140)):
            self.receive_lines_frame.columnconfigure(col,minsize=width)

    def add_receipt_all(self):
        try:
            if not self.receive_qty_entries:
                raise ValueError("Load a sent P.O. first.")
            invoice_number=self.receive_invoice_entry.get().strip()
            if not invoice_number:
                raise ValueError("Invoice Number is required before receiving.")
            entries=[]
            for oid,entry in self.receive_qty_entries.items():
                raw=entry.get().strip()
                qty=int(raw) if raw else 0
                if qty<0:
                    raise ValueError("Received quantities cannot be negative.")
                if qty:
                    entries.append((oid,qty))
            if not entries:
                raise ValueError("Enter at least one quantity greater than zero.")
            po=self.receive_po_entry.get().strip()
            if not messagebox.askyesno("Confirm Receiving",f"Record the entered quantities for {len(entries)} item line(s) under P.O. {po}?\n\nItems left blank or set to zero will be skipped.",parent=self.receipt_window):
                return
            total_units=0
            with connect() as c:
                for oid,qty in entries:
                    order=c.execute("SELECT o.part_id,o.qty_ordered,o.qty_received,p.stock,o.unit_cost,o.confirmed,o.sent,o.po FROM orders o JOIN parts p ON p.id=o.part_id WHERE o.id=%s",(oid,)).fetchone()
                    if not order:
                        raise ValueError(f"P.O. item {oid} was not found.")
                    pid,ordered,received,old_stock,unit_cost,confirmed,sent,row_po=order
                    if row_po!=po or not confirmed or not sent:
                        raise ValueError("One or more items do not belong to this sent P.O.")
                    remaining=ordered-received
                    if qty>remaining:
                        raise ValueError(f"Received quantity for item {oid} exceeds its remaining balance of {remaining}.")
                    receipt_cur = c.execute("INSERT INTO receipts (order_id,qty,received_date,unit_cost,invoice_number) VALUES (%s,%s,%s,%s,%s) RETURNING id", (oid,qty,date.today().isoformat(),unit_cost or 0,invoice_number))
                    self.last_receipt_id = receipt_cur.fetchone()[0]
                    c.execute("UPDATE orders SET qty_received=qty_received+%s WHERE id=%s",(qty,oid))
                    c.execute("UPDATE parts SET stock=%s,cost=%s WHERE id=%s",(old_stock+qty,unit_cost or 0,pid))
                    movement_cur = c.execute("INSERT INTO stock_movements (part_id,movement_type,quantity,reference,notes,movement_date,username,receipt_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",(pid,"STOCK IN",qty,f"PO {po}","Purchase order receiving",date.today().isoformat(),self.current_username or "",self.last_receipt_id))
                    movement_cur.fetchone()
                    total_units+=qty
            self.refresh_receipts(); self.refresh_orders(); self.refresh_parts(); self.refresh_home(); self.refresh_history(); self.refresh_report_summary()
            self.load_receiving_po()
            messagebox.showinfo("Receiving Saved",f"Recorded {total_units} unit(s) across {len(entries)} item line(s) for P.O. {po}.",parent=self.receipt_window)
            if messagebox.askyesno("Print Receipt","Would you like to print the last receipt entry?",parent=self.receipt_window):
                self.print_last_receipt()
        except (ValueError,TypeError,psycopg.Error) as e:
            messagebox.showerror("Cannot Receive P.O.",str(e),parent=self.receipt_window if self.receipt_window and self.receipt_window.winfo_exists() else None)

    def receive_order_selected(self,event=None):
        # Kept for compatibility with older receiving screens.
        return

    def add_receipt(self):
        try:
            sel=self.receive_item_tree.selection() if self.receive_item_tree and self.receive_item_tree.winfo_exists() else ()
            if not sel:
                raise ValueError("Load a P.O. and select an item line first.")
            oid=int(self.receive_item_tree.item(sel[0],"values")[0])
            qty=int(self.receive_qty.get())
            if qty<=0:
                raise ValueError("Quantity received must be greater than zero.")
            with connect() as c:
                order=c.execute("SELECT o.part_id,o.qty_ordered,o.qty_received,p.stock,o.unit_cost,o.confirmed,o.sent,o.po FROM orders o JOIN parts p ON p.id=o.part_id WHERE o.id=%s",(oid,)).fetchone()
                if not order:
                    raise ValueError("P.O. item was not found.")
                pid,ordered,received,old_stock,unit_cost,confirmed,sent,po=order
                if not confirmed or not sent:
                    raise ValueError("Only confirmed and sent P.O.s can be received.")
                remaining=ordered-received
                if remaining<=0:
                    raise ValueError("This item has already been fully received.")
                if qty>remaining:
                    raise ValueError(f"Quantity exceeds the remaining balance. Only {remaining} unit(s) remain.")
                cur=c.execute("INSERT INTO receipts (order_id,qty,received_date,unit_cost) VALUES (%s,%s,%s,%s) RETURNING id",(oid,qty,date.today().isoformat(),unit_cost or 0))
                self.last_receipt_id=cur.fetchone()[0]
                c.execute("UPDATE orders SET qty_received=qty_received+%s WHERE id=%s",(qty,oid))
                c.execute("UPDATE parts SET stock=%s,cost=%s WHERE id=%s",(old_stock+qty,unit_cost or 0,pid))
                movement_cur=c.execute("INSERT INTO stock_movements (part_id,movement_type,quantity,reference,notes,movement_date,username,receipt_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",(pid,"STOCK IN",qty,f"PO {po}","Purchase order receiving",date.today().isoformat(),self.current_username or "",self.last_receipt_id))
                movement_cur.fetchone()
            self.refresh_receipts(); self.refresh_orders(); self.refresh_parts(); self.refresh_home(); self.refresh_history(); self.refresh_report_summary()
            self.load_receiving_po()
            messagebox.showinfo("Receipt Saved",f"Received {qty} unit(s) for P.O. {po}. Cost was automatically taken from the P.O.")
            if messagebox.askyesno("Print Receipt","Would you like to print this receipt?"):
                self.print_last_receipt()
        except (ValueError,TypeError,psycopg.Error) as e:
            messagebox.showerror("Cannot Receive Item",str(e))

    def print_last_receipt(self):
        if not self.last_receipt_id:
            messagebox.showwarning("No Receipt", "Record a receipt first in this session.")
            return

        try:
            with connect() as c:
                current = c.execute(
                    """SELECT r.id, o.po, COALESCE(r.invoice_number, ''),
                              r.received_date, COALESCE(o.supplier, '')
                       FROM receipts r
                       JOIN orders o ON o.id = r.order_id
                       WHERE r.id = %s""",
                    (self.last_receipt_id,)
                ).fetchone()

                if not current:
                    messagebox.showerror("Receipt Not Found", "The receipt record could not be found.")
                    return

                receipt_id, po, invoice, received_date, supplier = current

                rows = c.execute(
                    """SELECT p.code, p.name, r.qty, COALESCE(r.unit_cost, 0)
                       FROM receipts r
                       JOIN orders o ON o.id = r.order_id
                       JOIN parts p ON p.id = o.part_id
                       WHERE o.po = %s
                         AND COALESCE(r.invoice_number, '') = %s
                         AND r.received_date = %s
                       ORDER BY r.id""",
                    (po, invoice, received_date)
                ).fetchall()

            vat_rate = float(self.get_setting("vat_percent", "12") or 0)
            factor = 1 + vat_rate / 100.0

            table_rows = []
            total_ex = 0.0
            total_vat = 0.0
            total_inc = 0.0

            for code, name, qty, unit_inc in rows:
                qty = int(qty or 0)
                unit_inc = float(unit_inc or 0)
                unit_ex = unit_inc / factor if factor else unit_inc
                unit_vat = unit_inc - unit_ex

                line_inc = qty * unit_inc
                line_ex = qty * unit_ex
                line_vat = qty * unit_vat

                total_inc += line_inc
                total_ex += line_ex
                total_vat += line_vat

                table_rows.append((
                    code,
                    name,
                    qty,
                    f"PHP {unit_ex:,.2f}",
                    f"PHP {unit_vat:,.2f}",
                    f"PHP {unit_inc:,.2f}",
                    f"PHP {line_ex:,.2f}",
                    f"PHP {line_vat:,.2f}",
                    f"PHP {line_inc:,.2f}"
                ))

            keys = (
                "Receipt ID", "P.O. Number", "Invoice Number",
                "Supplier", "Received Date", "VAT Rate"
            )
            details = (
                receipt_id, po, invoice or "-", supplier or "-",
                received_date, f"{vat_rate:g}%"
            )
            headers = (
                "Part Code", "Part Name", "Qty Received",
                "Unit Price Ex VAT", "Unit VAT", "Unit Price Inc VAT",
                "Total Ex VAT", "Total VAT", "Total Inc VAT"
            )
            summary = (
                ("TOTAL WITHOUT VAT", f"PHP {total_ex:,.2f}"),
                ("TOTAL VAT", f"PHP {total_vat:,.2f}"),
                ("TOTAL WITH VAT", f"PHP {total_inc:,.2f}")
            )

            self._open_printable_html(
                "Parts Receiving Receipt",
                list(zip(keys, details)),
                table_rows=table_rows,
                table_headers=headers,
                summary_rows=summary
            )

        except (ValueError, TypeError, psycopg.Error) as e:
            messagebox.showerror("Print Receipt", str(e))

    def view_receiving_po_details(self):
        sel = self.receipt_tree.selection()
        if not sel:
            messagebox.showwarning("Select P.O.", "Select a P.O. first.")
            return
        po = self.receipt_tree.item(sel[0], "values")[0]
        self._open_receiving_po_details(po)

    def _open_receiving_po_details(self, po):
        with connect() as c:
            header = c.execute(
                "SELECT MAX(o.supplier), MIN(o.order_date), "
                "(SELECT MAX(r.received_date) FROM receipts r "
                "JOIN orders ox ON ox.id=r.order_id WHERE ox.po=%s) "
                "FROM orders o WHERE o.po=%s", (po, po)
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

        total_received_cost = sum(
            float(row[5] or 0) * float(row[6] or 0) for row in history
        )

        win = tk.Toplevel(self.root)
        win.title(f"P.O. {po} - Receiving Details")
        self.fit_window(win, 950, 560, 780, 450)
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
        tree.configure(height=3)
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
        hist.configure(height=4)
        for row in history:
            vals = list(row)
            vals[6] = f"PHP {float(vals[6] or 0):,.2f}"
            hist.insert("", "end", iid=str(row[0]), values=vals)

        actions = ttk.Frame(win)
        actions.pack(side="bottom", fill="x", padx=12, pady=6)
        ttk.Label(
            win,
            text=f"TOTAL RECEIVED COST: PHP {total_received_cost:,.2f}",
            font=("Arial", 11, "bold")
        ).pack(side="bottom", anchor="e", padx=16, pady=(0, 6))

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

        win.update_idletasks()
        self.fit_window(win, 950, 560, 780, 450)
        win.lift()
        win.focus_force()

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

    def refresh_receipts(self):
        if not hasattr(self,"receipt_tree"):
            return
        self.clear_tree(self.receipt_tree)
        with connect() as c:
            rows=c.execute("""SELECT o.po,COALESCE(MAX(o.supplier),''),COUNT(*),SUM(o.qty_ordered),SUM(o.qty_received),SUM(o.qty_ordered-o.qty_received),MIN(o.order_date),(SELECT MAX(r.received_date) FROM receipts r JOIN orders ox ON ox.id=r.order_id WHERE ox.po=o.po),CASE WHEN SUM(o.qty_received)=0 THEN 'Pending' WHEN SUM(o.qty_received)<SUM(o.qty_ordered) THEN 'Partial' ELSE 'Complete' END FROM orders o WHERE o.confirmed=1 AND o.sent=1 GROUP BY o.po ORDER BY MAX(o.id) DESC""").fetchall()
        for row in rows:
            self.receipt_tree.insert("","end",values=row)
    def build_sales(self):
        ttk.Label(self.sales,text="Item Release / Sales",font=("Arial",17,"bold")).pack(anchor="w")
        ttk.Label(self.sales,text="View saved releases here. Double-click a sale to see its full details.").pack(anchor="w",pady=5)
        actions=ttk.Frame(self.sales)
        actions.pack(fill="x",pady=6)
        ttk.Button(actions,text="New Sales",command=self.open_sale_window).pack(side="left",padx=4)
        ttk.Button(actions,text="View Selected Sale",command=self.view_sale_details).pack(side="left",padx=4)
        ttk.Button(actions,text="Edit Selected Released Sale",command=self.edit_selected_sale).pack(side="left",padx=4)
        ttk.Button(actions,text="Print Selected Release Slip",command=self.print_selected_sale).pack(side="left",padx=4)
        ttk.Button(actions,text="Delete Selected Posted Sale",command=self.admin_delete_sale).pack(side="left",padx=4)
        self.sale_fields={}
        self.sale_window=None
        self.sales_tree=self.make_tree(self.sales,("id","date","customer","code","part_code","part_name","qty","price","total","payment","contact"),("Sale ID","Date","Customer","Customer Code","Part Code(s)","Part Name(s)","Qty","Unit Price (PHP)","Total (PHP)","Payment","Contact"))
        self.sales_total_label = ttk.Label(
            self.sales,
            text="TOTAL PURCHASED: PHP 0.00",
            font=("Arial", 11, "bold"),
            anchor="e"
        )
        self.sales_total_label.pack(fill="x", padx=10, pady=(0, 8))
        self.sales_tree.bind("<Double-1>",lambda e:self.view_sale_details())
        self.refresh_sales()

    def open_sale_window(self, preset=None):
        if self.sale_window is not None and self.sale_window.winfo_exists():
            self.sale_window.lift()
            if preset:
                for key, value in preset.items():
                    if key in self.sale_fields:
                        self.sale_fields[key].delete(0, "end")
                        self.sale_fields[key].insert(0, str(value or ""))
            return
        win = tk.Toplevel(self.root)
        self.sale_window = win
        win.title("New Sales / Item Release")
        self.fit_window(win, 1180, 720, 900, 560)
        ttk.Label(win, text="New Sales / Release Items to Customer", font=("Arial", 16, "bold")).pack(anchor="w", padx=12, pady=10)

        customer_frame = ttk.LabelFrame(win, text="Customer Details", padding=10)
        customer_frame.pack(fill="x", padx=10, pady=6)
        self.sale_fields = {}
        fields = [("Customer Name", "customer"), ("Customer Code", "code"),
                  ("Customer Address", "address"), ("Contact Number", "contact")]
        for i, (label, key) in enumerate(fields):
            row, col = divmod(i, 2)
            ttk.Label(customer_frame, text=label).grid(row=row*2, column=col, sticky="w", padx=5)
            if key == "code":
                ent = ttk.Combobox(customer_frame, width=42)
                ent.bind("<KeyRelease>", self.customer_code_search)
                ent.bind("<<ComboboxSelected>>", self.customer_selected)
                ent.bind("<FocusOut>", self.customer_code_lookup)
            elif key == "customer":
                ent = ttk.Combobox(customer_frame, width=42)
                ent.bind("<KeyRelease>", self.customer_name_search)
                ent.bind("<<ComboboxSelected>>", self.customer_name_selected)
                ent.bind("<FocusOut>", self.customer_name_lookup)
            else:
                ent = ttk.Entry(customer_frame, width=45)
            ent.grid(row=row*2+1, column=col, sticky="ew", padx=5, pady=4)
            self.sale_fields[key] = ent
        ttk.Label(customer_frame, text="Payment Type").grid(row=4, column=0, sticky="w", padx=5, pady=(8, 0))
        payment_entry = ttk.Combobox(customer_frame, width=42, values=("Cash", "Credit"), state="readonly")
        payment_entry.set("Cash")
        payment_entry.grid(row=5, column=0, sticky="w", padx=5, pady=4)
        self.sale_fields["payment_type"] = payment_entry
        ttk.Label(customer_frame, text="Sale Notes (optional)").grid(row=4, column=1, sticky="w", padx=5, pady=(8, 0))
        notes_entry = ttk.Entry(customer_frame, width=45)
        notes_entry.grid(row=5, column=1, sticky="ew", padx=5, pady=4)
        self.sale_fields["notes"] = notes_entry
        customer_frame.columnconfigure(0, weight=1)
        customer_frame.columnconfigure(1, weight=1)

        items_frame = ttk.LabelFrame(win, text="Items in This Sale", padding=8)
        items_frame.pack(fill="both", expand=True, padx=10, pady=6)
        ttk.Label(items_frame, text="Add as many parts as needed. Search by Part Code or Part Name; quantity and price are entered for each item.", foreground="#3B6D91").pack(anchor="w", padx=4, pady=(0, 6))
        headings = ttk.Frame(items_frame)
        headings.pack(fill="x", padx=3)
        for col, (label, width) in enumerate((("Part Code", 22), ("Part Name", 34), ("Quantity", 10), ("Unit Price (PHP)", 15), ("", 8))):
            ttk.Label(headings, text=label, width=width, font=("Arial", 9, "bold")).grid(row=0, column=col, sticky="w", padx=3)
        self.sale_items = []
        self.sale_items_container = ttk.Frame(items_frame)
        self.sale_items_container.pack(fill="both", expand=True)

        with connect() as c:
            parts = c.execute(
                "SELECT code,name FROM parts ORDER BY code"
            ).fetchall()
        sale_code_values = [f"{code} | {name}" for code, name in parts]
        sale_name_values = [f"{name} | {code}" for code, name in parts]
        self._sale_parts_cache = [{"code": str(code or ""), "name": str(name or "")} for code, name in parts]

        def add_item_row(initial=None):
            row_frame = ttk.Frame(self.sale_items_container)
            row_frame.pack(fill="x", pady=2)
            item = {}
            code_entry = ttk.Combobox(row_frame, width=22, values=sale_code_values)
            name_entry = ttk.Combobox(row_frame, width=34, values=sale_name_values)
            qty_entry = ttk.Entry(row_frame, width=10)
            price_entry = ttk.Entry(row_frame, width=15, state="readonly")
            item.update({"frame": row_frame, "part": code_entry, "part_name": name_entry, "qty": qty_entry, "price": price_entry})
            code_entry.bind("<KeyRelease>", self.sale_part_search)
            code_entry.bind("<<ComboboxSelected>>", self.fill_sale_price)
            code_entry.bind("<FocusOut>", self.fill_sale_price)
            name_entry.bind("<KeyRelease>", self.sale_part_search)
            name_entry.bind("<<ComboboxSelected>>", self.fill_sale_price)
            name_entry.bind("<FocusOut>", self.fill_sale_price)
            code_entry.grid(row=0, column=0, sticky="ew", padx=3)
            name_entry.grid(row=0, column=1, sticky="ew", padx=3)
            qty_entry.grid(row=0, column=2, sticky="w", padx=3)
            price_entry.grid(row=0, column=3, sticky="w", padx=3)
            remove_btn = ttk.Button(row_frame, text="Remove", command=lambda current=item: remove_item_row(current))
            remove_btn.grid(row=0, column=4, padx=3)
            for col, weight in ((0, 2), (1, 3)):
                row_frame.columnconfigure(col, weight=weight)
            self.sale_items.append(item)
            if initial:
                if initial.get("part"):
                    code_entry.insert(0, str(initial["part"]))
                if initial.get("part_name"):
                    name_entry.insert(0, str(initial["part_name"]))
                if initial.get("qty"):
                    qty_entry.insert(0, str(initial["qty"]))
                self.fill_sale_price(type("Event", (), {"widget": code_entry})())

        def remove_item_row(item):
            if len(self.sale_items) <= 1:
                messagebox.showinfo("At Least One Item", "A sale must contain at least one item.", parent=win)
                return
            self.sale_items.remove(item)
            item["frame"].destroy()

        ttk.Button(items_frame, text="+ Add Another Part", command=add_item_row).pack(anchor="w", padx=4, pady=6)
        add_item_row()
        if preset:
            for key, value in preset.items():
                if key in self.sale_fields:
                    self.sale_fields[key].delete(0, "end")
                    self.sale_fields[key].insert(0, str(value or ""))
            # A customer order preset starts with its requested part and quantity.
            if preset.get("part") or preset.get("part_name"):
                self.sale_items[0]["part"].insert(0, str(preset.get("part", "")))
                self.sale_items[0]["part_name"].insert(0, str(preset.get("part_name", "")))
                self.sale_items[0]["qty"].insert(0, str(preset.get("qty", "")))
                self.fill_sale_price(type("Event", (), {"widget": self.sale_items[0]["part"]})())

        buttons = ttk.Frame(win)
        buttons.pack(fill="x", padx=12, pady=10)
        ttk.Button(buttons, text="Save Sale / Release Items", command=self.add_sale).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="right", padx=4)

    def edit_selected_sale(self):
        if not self._can_perform("delete_posted_sales"):
            messagebox.showerror("Access Denied", "You do not have permission to edit released sales.")
            return
        selected = self.sales_tree.selection()
        if not selected:
            messagebox.showwarning("Select Sale", "Select a released sale first.")
            return
        sale_id = self.sales_tree.item(selected[0], "values")[0]
        try:
            record = api_request(f"/sales/{sale_id}", token=self.api_token)
        except (RuntimeError, ValueError, KeyError, TypeError) as err:
            messagebox.showerror("Load Sale Failed", str(err))
            return

        win = tk.Toplevel(self.root)
        win.title(f"Edit Released Sale - #{sale_id}")
        self.fit_window(win, 900, 700, 720, 520)
        fields = {}
        items = []
        ttk.Label(win, text=f"Edit Released Sale #{sale_id}", font=("Arial", 15, "bold")).pack(anchor="w", padx=12, pady=8)
        details = ttk.Frame(win, padding=10)
        details.pack(fill="x")
        definitions = (
            ("Release Date (YYYY-MM-DD)", "release_date", record.get("release_date", "")),
            ("Customer Name", "customer", record.get("customer_name", "")),
            ("Customer Code", "code", record.get("customer_code", "")),
            ("Payment Type", "payment_type", record.get("payment_type", "Cash")),
            ("Notes", "notes", record.get("notes", "")),
        )
        for row, (label, key, value) in enumerate(definitions):
            ttk.Label(details, text=label).grid(row=row, column=0, sticky="w", padx=4, pady=3)
            if key == "payment_type":
                widget = ttk.Combobox(details, values=("Cash", "Credit"), state="readonly", width=28)
                widget.set(value or "Cash")
            else:
                widget = ttk.Entry(details, width=42)
                widget.insert(0, str(value or ""))
            widget.grid(row=row, column=1, sticky="ew", padx=4, pady=3)
            fields[key] = widget
        details.columnconfigure(1, weight=1)

        ttk.Label(win, text="Released Items", font=("Arial", 11, "bold")).pack(anchor="w", padx=12, pady=(5, 2))
        item_area = ttk.Frame(win, padding=(10, 2))
        item_area.pack(fill="both", expand=True)
        headings = ttk.Frame(item_area)
        headings.pack(fill="x")
        for col, (label, width) in enumerate((("Part Code", 28), ("Quantity", 12), ("Recorded Unit Price (PHP)", 22))):
            ttk.Label(headings, text=label, width=width, font=("Arial", 9, "bold")).grid(row=0, column=col, sticky="w", padx=3)
        row_frame = ttk.Frame(item_area)
        row_frame.pack(fill="both", expand=True)

        try:
            part_result = api_request("/sales/parts", token=self.api_token)
            part_values = [f"{x.get('code', '')} | {x.get('name', '')}" for x in part_result.get("parts", [])]
        except (RuntimeError, ValueError, KeyError, TypeError):
            part_values = []

        def add_edit_item(part="", qty=1, price=None, original=False):
            line = ttk.Frame(row_frame)
            line.pack(fill="x", pady=2)
            part_box = ttk.Combobox(line, width=38, values=part_values)
            part_box.grid(row=0, column=0, sticky="w", padx=3)
            part_box.set(str(part or ""))
            qty_box = ttk.Entry(line, width=12)
            qty_box.grid(row=0, column=1, sticky="w", padx=3)
            qty_box.insert(0, str(qty or 1))
            price_box = ttk.Entry(line, width=22, state="readonly")
            price_box.grid(row=0, column=2, sticky="w", padx=3)
            self.set_entry_text(price_box, "" if price is None else f"{float(price):.2f}")
            item = {"part": part_box, "qty": qty_box, "price": price_box, "original": original}
            items.append(item)

            def selected_part(event=None):
                raw = part_box.get().strip()
                code = raw.split(" | ", 1)[0].strip()
                if not code:
                    return
                pricing = self.get_part_pricing(code)
                if pricing is not None:
                    self.set_entry_text(price_box, f"{pricing[2]:.2f}")
                    item["original"] = False

            part_box.bind("<<ComboboxSelected>>", selected_part)
            ttk.Button(line, text="Remove", command=lambda: (items.remove(item), line.destroy())).grid(row=0, column=3, padx=5)

        for saved in record.get("items", []):
            add_edit_item(saved.get("part", ""), saved.get("qty", 1), saved.get("unit_price", 0), True)
        if not items:
            add_edit_item()
        ttk.Button(item_area, text="Add Item", command=add_edit_item).pack(anchor="w", pady=6)

        def save_changes():
            try:
                release_date = fields["release_date"].get().strip()
                date.fromisoformat(release_date)
                customer = fields["customer"].get().strip()
                if not customer:
                    raise ValueError("Customer name is required.")
                prepared = []
                for number, item in enumerate(items, start=1):
                    raw = item["part"].get().strip()
                    if " | " in raw:
                        raw = raw.split(" | ", 1)[0].strip()
                    if not raw:
                        raise ValueError(f"Select a part for item {number}.")
                    qty = int(item["qty"].get().strip())
                    if qty <= 0:
                        raise ValueError(f"Quantity for item {number} must be greater than zero.")
                    prepared.append({"part": raw, "qty": qty})
                if not prepared:
                    raise ValueError("A released sale must contain at least one item.")

                payload = {
                    "customer": customer,
                    "code": fields["code"].get().strip().split(" | ", 1)[0],
                    "release_date": release_date,
                    "payment_type": fields["payment_type"].get().strip() or "Cash",
                    "notes": fields["notes"].get().strip(),
                    "items": prepared,
                }

                save_button.configure(state="disabled")
                cancel_button.configure(state="disabled")
                status_label.configure(text="Saving changes...")

                def save_finished(result):
                    if isinstance(result, Exception):
                        try:
                            if win.winfo_exists():
                                save_button.configure(state="normal")
                                cancel_button.configure(state="normal")
                                status_label.configure(text="")
                                messagebox.showerror(
                                    "Update Sale Failed", str(result), parent=win
                                )
                        except tk.TclError:
                            pass
                        return

                    refresh_error = None
                    try:
                        self.refresh_sales()
                        self.refresh_parts()
                        self.refresh_home()
                        self.refresh_history()
                        self.refresh_report_summary()
                        if hasattr(self, "sales_profit_tree"):
                            self.refresh_sales_profit_report()
                    except Exception as err:
                        refresh_error = err

                    try:
                        if win.winfo_exists():
                            win.destroy()
                            if refresh_error:
                                messagebox.showwarning(
                                    "Sale Updated",
                                    "The sale was saved, but some screens could not refresh: "
                                    + str(refresh_error),
                                    parent=self.root
                                )
                            else:
                                messagebox.showinfo(
                                    "Sale Updated",
                                    "Released sale updated successfully.",
                                    parent=self.root
                                )
                    except tk.TclError:
                        pass

                self._run_sale_async(
                    lambda: api_request(
                        f"/sales/{sale_id}",
                        method="PUT",
                        payload=payload,
                        token=self.api_token
                    ),
                    save_finished
                )

            except (RuntimeError, ValueError, KeyError, TypeError) as err:
                messagebox.showerror("Update Sale Failed", str(err), parent=win)

        buttons = ttk.Frame(win, padding=10)
        buttons.pack(fill="x")
        status_label = ttk.Label(buttons, text="")
        status_label.pack(side="left", padx=8)
        save_button = ttk.Button(
            buttons, text="Save Changes", command=save_changes
        )
        save_button.pack(side="left", padx=4)
        cancel_button = ttk.Button(
            buttons, text="Cancel", command=win.destroy
        )
        cancel_button.pack(side="right", padx=4)

    def view_sale_details(self):
        sel = self.sales_tree.selection()
        if not sel:
            messagebox.showwarning("Select Sale", "Select a saved sale first.")
            return
        sale_id = self.sales_tree.item(sel[0], "values")[0]
        with connect() as c:
            header = c.execute("SELECT id,release_date,customer_name,customer_code,customer_address,contact_number,payment_type,COALESCE(notes,'') FROM sales WHERE id=%s", (sale_id,)).fetchone()
            rows = c.execute("SELECT p.code,p.name,s.quantity,s.unit_price,s.total FROM sales s JOIN parts p ON p.id=s.part_id WHERE COALESCE(NULLIF(s.sale_group,0),s.id)=COALESCE((SELECT NULLIF(sale_group,0) FROM sales WHERE id=%s),%s) ORDER BY s.id", (sale_id, sale_id)).fetchall()
        if not header:
            return
        win = tk.Toplevel(self.root)
        win.title(f"Sale Details - #{sale_id}")
        self.fit_window(win, 850, 570, 650, 450)
        ttk.Label(win, text=f"Sale / Release #{sale_id}", font=("Arial", 15, "bold")).pack(anchor="w", padx=12, pady=10)
        body = ttk.Frame(win, padding=12)
        body.pack(fill="both", expand=True)
        labels = ("Sale ID", "Release Date", "Customer Name", "Customer Code", "Customer Address", "Contact Number", "Payment Type", "Notes")
        customer_box = ttk.Frame(body)
        customer_box.pack(fill="x", pady=(0, 8))
        for label, value in zip(labels, header):
            line = ttk.Frame(customer_box)
            line.pack(fill="x", pady=2)
            ttk.Label(line, text=label, font=("Arial", 10, "bold"), width=20).pack(side="left", anchor="w")
            ttk.Label(line, text=str(value if value not in (None, "") else "-"), wraplength=600).pack(side="left", anchor="w")
        ttk.Label(body, text="Released Items", font=("Arial", 11, "bold")).pack(anchor="w", pady=(6, 2))
        grand_total = sum(float(r[4] or 0) for r in rows)
        ttk.Label(
            body,
            text=f"GRAND TOTAL: PHP {grand_total:,.2f}",
            font=("Arial", 12, "bold")
        ).pack(anchor="e", pady=(2, 8))

        tree = self.make_tree(body, ("code", "name", "qty", "price", "total"), ("Part Code", "Part Name", "Quantity", "Unit Price", "Line Total"))
        for row in rows:
            tree.insert("", "end", values=(row[0], row[1], row[2], f"PHP {float(row[3] or 0):,.2f}", f"PHP {float(row[4] or 0):,.2f}"))
        ttk.Button(win, text="Print Release Slip", command=lambda: self.print_sale_by_id(sale_id)).pack(anchor="w", padx=12, pady=8)

    def print_sale_by_id(self, sale_id):
        with connect() as c:
            header = c.execute("SELECT id,release_date,customer_name,customer_code,customer_address,contact_number,payment_type,COALESCE(notes,'') FROM sales WHERE id=%s", (sale_id,)).fetchone()
            items = c.execute("SELECT p.code,p.name,s.quantity,s.unit_price,s.total FROM sales s JOIN parts p ON p.id=s.part_id WHERE COALESCE(NULLIF(s.sale_group,0),s.id)=COALESCE((SELECT NULLIF(sale_group,0) FROM sales WHERE id=%s),%s) ORDER BY s.id", (sale_id, sale_id)).fetchall()
        if header:
            keys = ("Release/Sale ID", "Release Date", "Customer Name", "Customer Code", "Address", "Contact Number", "Payment Type", "Notes")
            details = list(zip(keys, header))
            item_rows = [(r[0], r[1], r[2], f"PHP {float(r[3] or 0):,.2f}", f"PHP {float(r[4] or 0):,.2f}") for r in items]
            self._open_printable_html("Customer Release Slip", details, item_rows, ("Part Code", "Part Name", "Quantity", "Unit Price", "Line Total"), total_label="TOTAL PURCHASED", total_value=f"PHP {sum(float(r[4] or 0) for r in items):,.2f}")


    def add_sale(self):
        f = {k: e.get().strip() for k, e in self.sale_fields.items()}

        try:
            if not f.get("customer"):
                raise ValueError("Customer name is required.")

            if not getattr(self, "sale_items", []):
                raise ValueError("Add at least one part to this sale.")

            prepared = []

            for number, item in enumerate(self.sale_items, start=1):
                raw = item["part"].get().strip()

                if not raw:
                    raw = item["part_name"].get().strip()

                if " | " in raw:
                    raw = raw.split(" | ", 1)[0].strip()

                if not raw:
                    raise ValueError(f"Select a part for item {number}.")

                try:
                    qty = int(item["qty"].get().strip())
                except (ValueError, TypeError):
                    raise ValueError(
                        f"Enter a whole-number quantity for item {number}."
                    )

                if qty <= 0:
                    raise ValueError(
                        f"Quantity for item {number} must be greater than zero."
                    )

                prepared.append({
                    "part": raw,
                    "qty": qty
                })

            customer_code = f.get("code", "").split(" | ", 1)[0].strip()

            payload = {
                "customer": f["customer"],
                "code": customer_code,
                "payment_type": f.get("payment_type") or "Cash",
                "notes": f.get("notes", ""),
                "items": prepared
            }

            result = api_request(
                "/sales",
                method="POST",
                payload=payload,
                token=self.api_token
            )

            first_sale_id = result["sale_id"]
            grand_total = float(result["grand_total"])
            item_count = int(result["item_count"])

            if self.sale_window is not None and self.sale_window.winfo_exists():
                self.sale_window.destroy()

            self.sale_window = None
            self.sale_fields = {}
            self.sale_items = []

            def refresh_after_sale_saved():
                for refresh in (
                    self.refresh_sales,
                    self.refresh_parts,
                    self.refresh_home,
                    self.refresh_history,
                    self.refresh_report_summary,
                ):
                    try:
                        refresh()
                    except Exception as refresh_error:
                        print(f"Post-sale refresh error: {refresh_error}")

            self.root.after(100, refresh_after_sale_saved)

            messagebox.showinfo(
                "Sale Saved",
                f"{item_count} item(s) released successfully under "
                f"Sale #{first_sale_id}. Grand Total: PHP {grand_total:,.2f}"
            )

        except (ValueError, RuntimeError, KeyError, TypeError) as e:
            messagebox.showerror("Cannot Release Items", str(e))



    def refresh_sales(self):
        if not hasattr(self, "sales_tree"):
            return

        self.clear_tree(self.sales_tree)

        try:
            result = api_request(
                "/sales",
                token=self.api_token
            )

            rows = result.get("sales", [])
            total_purchase = 0.0

            for row in rows:
                try:
                    total_purchase += float(str(row.get("total") or 0).replace(",", ""))
                except (ValueError, TypeError):
                    pass
                display = [
                    row.get("id"),
                    row.get("release_date"),
                    row.get("customer_name", ""),
                    row.get("customer_code", ""),
                    row.get("part_codes", ""),
                    row.get("part_names", ""),
                    row.get("quantity", 0),
                    row.get("unit_price", "0.00"),
                    row.get("total", 0),
                    row.get("payment_type", "Unspecified"),
                    row.get("contact_number", "")
                ]

                display[7] = (
                    f"PHP {display[7]}"
                    if display[7] != "Multiple"
                    else "Multiple"
                )
                display[8] = f"PHP {float(display[8] or 0):,.2f}"

                self.sales_tree.insert("", "end", values=display)

            if hasattr(self, "sales_total_label"):
                self.sales_total_label.configure(
                    text=f"TOTAL PURCHASED: PHP {total_purchase:,.2f}"
                )

        except (RuntimeError, ValueError, TypeError) as e:
            messagebox.showerror("Sales History", str(e))




    def _run_sale_async(self, work, callback):
        def worker():
            try:
                result = work()
            except Exception as err:
                result = err
            self._sale_async_queue.put((callback, result))

        threading.Thread(target=worker, daemon=True).start()

    def _process_sale_async_queue(self):
        try:
            while True:
                callback, result = self._sale_async_queue.get_nowait()
                try:
                    callback(result)
                except Exception as err:
                    messagebox.showerror("New Sales", str(err))
        except queue.Empty:
            pass

        try:
            if self.root.winfo_exists():
                self.root.after(50, self._process_sale_async_queue)
        except tk.TclError:
            pass

    def _run_po_async(self, work, callback):
        def worker():
            try:
                result = work()
            except Exception as err:
                result = err
            self._po_async_queue.put((callback, result))

        threading.Thread(target=worker, daemon=True).start()

    def _process_po_async_queue(self):
        try:
            while True:
                callback, result = self._po_async_queue.get_nowait()
                try:
                    callback(result)
                except Exception as err:
                    messagebox.showerror("Purchase Order", str(err))
        except queue.Empty:
            pass

        try:
            if self.root.winfo_exists():
                self.root.after(50, self._process_po_async_queue)
        except tk.TclError:
            pass

    def customer_code_search(self, event=None):
        widget = self.sale_fields.get("code")
        if widget:
            self._schedule_sale_customer_search(widget, by_name=False)

    def _schedule_sale_customer_search(self, widget, by_name=False):
        old = getattr(widget, "_sale_customer_search_after_id", None)
        if old:
            try:
                widget.after_cancel(old)
            except tk.TclError:
                pass

        term = widget.get().strip()
        if not term:
            widget.configure(values=[])
            return

        widget._sale_customer_search_after_id = widget.after(
            350,
            lambda w=widget, t=term, n=by_name:
                self._perform_sale_customer_search(w, t, n)
        )

    def _perform_sale_customer_search(self, widget, term, by_name=False):
        try:
            if not widget.winfo_exists() or widget.get().strip() != term:
                return
        except tk.TclError:
            return

        query = urllib.parse.urlencode({"search": term})

        def work():
            return api_request(
                f"/sales/customers?{query}",
                token=self.api_token
            ).get("customers", [])

        def done(result):
            if isinstance(result, Exception):
                return
            try:
                if not widget.winfo_exists() or widget.get().strip() != term:
                    return

                self._sale_customer_cache = getattr(
                    self, "_sale_customer_cache", {}
                )
                for row in result:
                    code = (row.get("customer_code") or "").casefold()
                    name = (row.get("customer_name") or "").casefold()
                    if code:
                        self._sale_customer_cache[("code", code)] = row
                    if name:
                        self._sale_customer_cache[("name", name)] = row

                if by_name:
                    values = [
                        f"{row.get('customer_name', '')} | {row.get('customer_code', '')}"
                        for row in result
                    ]
                else:
                    values = [
                        f"{row.get('customer_code', '')} | {row.get('customer_name', '')}"
                        for row in result
                    ]
                widget.configure(values=values)
                self.auto_post_combobox(widget)
            except tk.TclError:
                return

        self._run_sale_async(work, done)

    def customer_selected(self, event=None):
        widget = self.sale_fields.get("code")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip()
            )

    def customer_code_lookup(self, event=None):
        widget = self.sale_fields.get("code")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip()
            )

    def customer_name_search(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self._schedule_sale_customer_search(widget, by_name=True)

    def customer_name_selected(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip(),
                by_name=True
            )

    def customer_name_lookup(self, event=None):
        widget = self.sale_fields.get("customer")
        if widget:
            self.fill_customer_release_fields(
                widget.get().strip().split(" | ", 1)[0].strip(),
                by_name=True
            )

    def fill_customer_release_fields(self, value, by_name=False):
        if not value:
            return

        expected = value.strip()
        cache = getattr(self, "_sale_customer_cache", {})
        row = cache.get((
            "name" if by_name else "code",
            expected.casefold()
        ))

        if row:
            fields = {
                "code": "customer_code",
                "customer": "customer_name",
                "address": "address",
                "contact": "contact_number"
            }
            for key, field_name in fields.items():
                entry = self.sale_fields.get(key)
                if entry:
                    entry.delete(0, "end")
                    entry.insert(0, row.get(field_name) or "")
            return

        source_key = "customer" if by_name else "code"
        source_widget = self.sale_fields.get(source_key)
        query = urllib.parse.urlencode({
            "search": expected,
            "exact": "true",
            "by_name": "true" if by_name else "false"
        })

        def work():
            result = api_request(
                f"/sales/customers?{query}",
                token=self.api_token
            )
            rows = result.get("customers", [])
            return rows[0] if rows else None

        def done(row):
            if isinstance(row, Exception):
                messagebox.showerror("Customer Lookup", str(row))
                return
            try:
                if source_widget and source_widget.winfo_exists():
                    current = source_widget.get().strip().split(" | ", 1)[0].strip()
                    if current.casefold() != expected.casefold():
                        return

                if row:
                    cache_key = (
                        "name" if by_name else "code",
                        expected.casefold()
                    )
                    self._sale_customer_cache = getattr(
                        self, "_sale_customer_cache", {}
                    )
                    self._sale_customer_cache[cache_key] = row

                fields = {
                    "code": "customer_code",
                    "customer": "customer_name",
                    "address": "address",
                    "contact": "contact_number"
                }
                for key, field_name in fields.items():
                    entry = self.sale_fields.get(key)
                    if entry:
                        entry.delete(0, "end")
                        if row:
                            entry.insert(0, row.get(field_name) or "")
            except tk.TclError:
                return

        self._run_sale_async(work, done)

    def build_customer_orders(self):
        ttk.Label(self.customer_orders, text="Customer Orders", font=("Arial", 17, "bold")).pack(anchor="w")
        ttk.Label(self.customer_orders, text="Record customer requests separately from supplier purchase orders. Orders do not reduce stock until released.").pack(anchor="w", pady=4)
        form = ttk.LabelFrame(self.customer_orders, text="New Customer Order", padding=10)
        form.pack(fill="x", pady=8)
        self.co_fields = {}
        labels = [("Customer name or code", "customer_lookup"), ("Customer Code", "code"), ("Customer Name", "customer"),
                  ("Address", "address"), ("Contact", "contact"), ("Part Code", "part"), ("Quantity", "qty"), ("Unit Price (PHP)", "price")]
        for i,(label,key) in enumerate(labels):
            r,col=divmod(i,4)
            ttk.Label(form,text=label).grid(row=r*2,column=col,sticky="w",padx=4)
            if key == "customer_lookup":
                ent=ttk.Combobox(form,width=24)
                ent.bind("<KeyRelease>", self.customer_order_lookup_search)
                ent.bind("<<ComboboxSelected>>", self.customer_order_selected)
                ent.bind("<FocusOut>", self.customer_order_lookup)
            elif key == "part":
                ent=ttk.Combobox(form,width=24)
                try:
                    result = api_request(
                        "/customer-orders/parts",
                        token=self.api_token
                    )
                    ent.configure(
                        values=[
                            item.get("code", "")
                            for item in result.get("parts", [])
                        ]
                    )
                except RuntimeError as err:
                    messagebox.showerror("Customer Order Parts", str(err))
                    ent.configure(values=[])
                ent.bind("<<ComboboxSelected>>", self.fill_customer_order_price)
                ent.bind("<FocusOut>", self.fill_customer_order_price)
            elif key == "price":
                ent=ttk.Entry(form,width=24,state="readonly")
            else: ent=ttk.Entry(form,width=24)
            ent.grid(row=r*2+1,column=col,sticky="ew",padx=4,pady=3)
            self.co_fields[key]=ent
        ttk.Button(form,text="Save Customer Order",command=self.save_customer_order).grid(row=4,column=0,columnspan=2,pady=7)
        ttk.Button(form,text="Clear",command=self.clear_customer_order_form).grid(row=4,column=2,columnspan=2,pady=7)
        actions=ttk.Frame(self.customer_orders); actions.pack(anchor="w",pady=5)
        ttk.Button(actions,text="Load Selected Order to Release",command=self.load_customer_order_to_release).pack(side="left",padx=4)
        ttk.Button(actions,text="Mark Selected Completed",command=self.complete_customer_order).pack(side="left",padx=4)
        ttk.Button(actions,text="Print Selected Order",command=self.print_selected_customer_order).pack(side="left",padx=4)
        self.customer_orders_tree=self.make_tree(self.customer_orders,
          ("id","date","code","customer","part","qty","price","total","status"),
          ("Order ID","Date","Customer Code","Customer","Part Code","Qty","Unit Price","Total","Status"))
        self.refresh_customer_orders()

    def customer_order_lookup_search(self, event=None):
        widget = self.co_fields.get("customer_lookup")
        term = widget.get().strip() if widget else ""

        if not term:
            widget.configure(values=[])
            return

        try:
            query = urllib.parse.urlencode({"search": term})
            result = api_request(
                f"/customer-orders/customers?{query}",
                token=self.api_token
            )

            widget.configure(
                values=[
                    f"{item.get('customer_code', '')} | {item.get('customer_name', '')}"
                    for item in result.get("customers", [])
                ]
            )

        except RuntimeError as err:
            messagebox.showerror("Customer Lookup", str(err))

    def customer_order_selected(self, event=None):
        value = self.co_fields["customer_lookup"].get().strip()
        code = value.split(" | ", 1)[0]
        self.fill_customer_order_fields(code)

    def customer_order_lookup(self, event=None):
        value = self.co_fields["customer_lookup"].get().strip()

        if " | " in value:
            value = value.split(" | ", 1)[0]

        self.fill_customer_order_fields(value)

    def fill_customer_order_fields(self, code):
        row = None

        try:
            query = urllib.parse.urlencode({
                "exact": code,
                "by_name": "false"
            })
            result = api_request(
                f"/customer-orders/customers?{query}",
                token=self.api_token
            )

            customers = result.get("customers", [])
            if customers:
                row = customers[0]

            if not row and code:
                query = urllib.parse.urlencode({
                    "exact": code,
                    "by_name": "true"
                })
                result = api_request(
                    f"/customer-orders/customers?{query}",
                    token=self.api_token
                )
                customers = result.get("customers", [])
                if customers:
                    row = customers[0]

        except RuntimeError as err:
            messagebox.showerror("Customer Lookup", str(err))
            return

        for key in ("code", "customer", "address", "contact"):
            self.co_fields[key].delete(0, "end")

        if row:
            values = (
                row.get("customer_code"),
                row.get("customer_name"),
                row.get("address"),
                row.get("contact_number")
            )

            for key, value in zip(("code", "customer", "address", "contact"), values):
                self.co_fields[key].insert(0, value or "")
    def save_customer_order(self):
        f = {k: e.get().strip() for k, e in self.co_fields.items()}

        try:
            if not f["code"] or not f["part"]:
                raise ValueError("Select a registered customer and enter a part code.")

            qty = int(f["qty"])

            if qty <= 0:
                raise ValueError("Quantity must be positive.")

            result = api_request(
                "/customer-orders",
                method="POST",
                payload={
                    "customer_code": f["code"],
                    "part": f["part"],
                    "quantity": qty
                },
                token=self.api_token
            )

            total = float(result.get("total") or 0)

            self.refresh_customer_orders()
            self.clear_customer_order_form()

            messagebox.showinfo(
                "Order Saved",
                f"Customer order saved. Total: PHP {total:,.2f}. Stock was not deducted."
            )

        except (ValueError, RuntimeError, TypeError) as err:
            messagebox.showerror("Cannot Save Order", str(err))

    def clear_customer_order_form(self):
        for key, e in self.co_fields.items():
            self.set_entry_text(e, "") if key == "price" else e.delete(0,"end")

    def refresh_customer_orders(self):
        if not hasattr(self, "customer_orders_tree"):
            return

        self.clear_tree(self.customer_orders_tree)

        try:
            result = api_request(
                "/customer-orders",
                token=self.api_token
            )

            for row in result.get("orders", []):
                display = [
                    row.get("id", ""),
                    row.get("order_date", ""),
                    row.get("customer_code", ""),
                    row.get("customer_name", ""),
                    row.get("part_code", ""),
                    row.get("quantity", 0),
                    f"PHP {float(row.get('unit_price') or 0):,.2f}",
                    f"PHP {float(row.get('total') or 0):,.2f}",
                    row.get("status", "")
                ]

                self.customer_orders_tree.insert(
                    "",
                    "end",
                    values=display
                )

        except (RuntimeError, TypeError, ValueError) as err:
            messagebox.showerror("Customer Order History", str(err))

    def load_customer_order_to_release(self):
        sel = self.customer_orders_tree.selection()

        if not sel:
            messagebox.showwarning("Select Order", "Select an order first.")
            return

        vals = self.customer_orders_tree.item(sel[0], "values")
        oid = vals[0]

        try:
            row = api_request(
                f"/customer-orders/{oid}",
                token=self.api_token
            )

            if row.get("status") != "Pending":
                messagebox.showwarning(
                    "Order Status",
                    "Only pending orders can be loaded for release."
                )
                return

            preset = {
                "code": row.get("customer_code", ""),
                "customer": row.get("customer_name", ""),
                "address": row.get("customer_address", ""),
                "contact": row.get("contact_number", ""),
                "part": row.get("part_code", ""),
                "qty": row.get("quantity", 1)
            }

            self.open_sale_window(preset)

            if getattr(self, "sale_items", []):
                self.set_entry_text(
                    self.sale_items[0]["price"],
                    f"{float(row.get('unit_price') or 0):.2f}"
                )

        except (RuntimeError, TypeError, ValueError) as err:
            messagebox.showerror("Load Customer Order", str(err))
    def complete_customer_order(self):
        sel = self.customer_orders_tree.selection()

        if not sel:
            messagebox.showwarning("Select Order", "Select an order first.")
            return

        oid = self.customer_orders_tree.item(sel[0], "values")[0]

        try:
            api_request(
                f"/customer-orders/{oid}/complete",
                method="PUT",
                token=self.api_token
            )

            self.refresh_customer_orders()

            messagebox.showinfo(
                "Order Completed",
                "Customer order marked as Completed."
            )

        except RuntimeError as err:
            messagebox.showerror("Complete Customer Order", str(err))


    def _open_printable_html(self, title, record_rows, table_rows=None, table_headers=None, total_label=None, total_value=None, summary_rows=None):
        import html, webbrowser
        pairs=[]
        for i in range(0, len(record_rows), 2):
            cells="".join(f"<th>{html.escape(str(k))}</th><td>{html.escape(str(v))}</td>" for k,v in record_rows[i:i+2])
            pairs.append(f"<tr>{cells}</tr>")
        rows_html="".join(pairs)
        item_html=""
        if table_rows is not None and table_headers:
            head="".join(f"<th>{html.escape(str(h))}</th>" for h in table_headers)
            body="".join("<tr>"+"".join(f"<td>{html.escape(str(v))}</td>" for v in row)+"</tr>" for row in table_rows)
            total_html = f"<div class='grand-total'>{html.escape(str(total_label))}: {html.escape(str(total_value))}</div>" if total_label and total_value is not None else ""
            summary_html="".join(f"<div class='grand-total'>{html.escape(str(k))}: {html.escape(str(v))}</div>" for k,v in (summary_rows or []))
            item_html=f"<h3>Purchased Items</h3><table class='items'><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>{total_html}{summary_html}"
        with connect() as c:
            settings_rows = c.execute(
                "SELECT setting_key, setting_value FROM app_settings WHERE setting_key IN (%s, %s, %s, %s)",
                ("company_name", "company_address", "company_phone", "company_details")
            ).fetchall()
        company_settings = {row[0]: (row[1] or "").strip() for row in settings_rows}
        company_name = company_settings.get("company_name", "") or "DIS - DETAILED INFORMATION SYSTEM"
        company_lines = "<br>".join(
            html.escape(company_settings.get(key, ""))
            for key in ("company_address", "company_phone", "company_details")
            if company_settings.get(key, "")
        )
        content=f"""<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>
        <style>body{{font-family:Arial,sans-serif;margin:35px;color:#111}}h1{{text-align:center;margin-bottom:4px}}.company{{text-align:center;white-space:pre-line;color:#444}}table{{border-collapse:collapse;width:100%;margin-top:14px}}th,td{{border:1px solid #777;padding:5px 7px;text-align:left;font-size:11px}}th{{background:#eee}}table.details{{table-layout:auto}}table.details th{{white-space:nowrap;width:1%}}table.details td{{width:24%}}table.items th,table.items td{{padding:4px 6px;font-size:10px}}.grand-total{{text-align:right;font-size:15px;font-weight:bold;margin-top:12px;padding:8px;border-top:2px solid #111}}.print{{margin-bottom:15px}}@media print{{.print{{display:none}}}}</style></head>
        <body><button class='print' onclick='window.print()'>Print</button><h1>{html.escape(company_name)}</h1><div class='company'>{company_lines}</div><h2 style='text-align:center'>{html.escape(title)}</h2><table class='details'>{rows_html}</table>{item_html}</body></html>"""
        path=APP_DIR / "print_preview.html"
        path.write_text(content,encoding="utf-8")
        webbrowser.open(path.as_uri())

    def print_selected_sale(self):
        sel=self.sales_tree.selection() if hasattr(self,"sales_tree") else ()
        if not sel:
            messagebox.showwarning("Select Release","Select a saved release first.")
            return
        sale_id=self.sales_tree.item(sel[0],"values")[0]
        self.print_sale_by_id(sale_id)
    def print_selected_customer_order(self):
        sel = self.customer_orders_tree.selection() if hasattr(self, "customer_orders_tree") else ()

        if not sel:
            messagebox.showwarning("Select Order", "Select a customer order first.")
            return

        order_id = self.customer_orders_tree.item(sel[0], "values")[0]

        try:
            row = api_request(
                f"/customer-orders/{order_id}",
                token=self.api_token
            )

            keys = (
                "Customer Order ID",
                "Order Date",
                "Customer Name",
                "Customer Code",
                "Address",
                "Contact Number",
                "Part Code",
                "Part Name",
                "Quantity",
                "Unit Price",
                "Total",
                "Status"
            )

            vals = [
                row.get("id", ""),
                row.get("order_date", ""),
                row.get("customer_name", ""),
                row.get("customer_code", ""),
                row.get("customer_address", ""),
                row.get("contact_number", ""),
                row.get("part_code", ""),
                row.get("part_name", ""),
                row.get("quantity", ""),
                f"PHP {float(row.get('unit_price') or 0):,.2f}",
                f"PHP {float(row.get('total') or 0):,.2f}",
                row.get("status", "")
            ]

            self._open_printable_html(
                "Customer Order Slip",
                list(zip(keys, vals))
            )

        except (RuntimeError, TypeError, ValueError) as err:
            messagebox.showerror("Print Customer Order", str(err))


    def build_customers(self):
        ttk.Label(
            self.customers,
            text="Customer Management",
            font=("Arial", 17, "bold")
        ).pack(anchor="w")

        ttk.Label(
            self.customers,
            text="View and manage customer records. Saved customers auto-fill the Item Release form."
        ).pack(anchor="w", pady=5)

        actions = ttk.Frame(self.customers)
        actions.pack(fill="x", pady=8)

        if self._can_perform("add_customers"):
            ttk.Button(
                actions,
                text="+ Add Customer",
                command=lambda: self.open_customer_editor(new=True)
            ).pack(side="left", padx=4)

        if self._can_perform("edit_customers"):
            ttk.Button(
                actions,
                text="Edit Selected",
                command=self.open_customer_editor
            ).pack(side="left", padx=4)

        if self._can_perform("delete_customers"):
            ttk.Button(
                actions,
                text="Delete Selected",
                command=self.delete_customer
            ).pack(side="left", padx=4)

        self.customer_search = ttk.Entry(self.customers, width=50)
        self.customer_search.pack(anchor="w", pady=(8, 6))
        self.customer_search.insert(
            0,
            "Search customers by code, name, or contact..."
        )
        self.customer_search.bind("<KeyRelease>", self.schedule_customer_search)
        self.customer_search.bind("<FocusIn>", self.customer_search_focus_in)
        self.customer_search.bind("<FocusOut>", self.customer_search_focus_out)

        self.customer_tree = self.make_tree(
            self.customers,
            ("id", "code", "name", "address", "contact", "email", "notes"),
            ("ID", "Customer Code", "Customer Name", "Address",
             "Contact", "Email", "Notes")
        )
        self.customer_tree.bind("<Double-1>", self.open_customer_editor)

        self.refresh_customers()

    def open_customer_editor(self, event=None, new=False):
        if not self._can_perform("add_customers" if new else "edit_customers"):
            messagebox.showerror("Permission Denied", "You do not have permission to perform this customer action.")
            return
        selected = self.customer_tree.selection()
        customer_id = None

        if not new and selected:
            customer_id = self.customer_tree.item(
                selected[0], "values"
            )[0]
        elif event is not None:
            return

        row = {}

        if customer_id:
            try:
                row = api_request(
                    f"/customers/{customer_id}",
                    token=self.api_token
                )
            except RuntimeError as err:
                messagebox.showerror("Customer", str(err))
                return

        win = tk.Toplevel(self.root)
        win.title(
            "Edit Customer" if customer_id else "Add Customer"
        )
        self.fit_window(win, 760, 430, 620, 360)
        win.transient(self.root)
        win.grab_set()

        heading = (
            "Edit Customer Details"
            if customer_id else "New Customer Details"
        )
        ttk.Label(
            win,
            text=heading,
            font=("Arial", 15, "bold")
        ).pack(anchor="w", padx=12, pady=10)

        form = ttk.LabelFrame(
            win,
            text="Customer Information",
            padding=12
        )
        form.pack(fill="both", expand=True, padx=12, pady=6)

        fields = (
            ("Customer Code", "customer_code"),
            ("Customer Name / Company", "customer_name"),
            ("Address", "address"),
            ("Contact Number", "contact_number"),
            ("Email", "email"),
            ("Notes", "notes")
        )

        entries = {}

        for i, (label, key) in enumerate(fields):
            r, col = divmod(i, 2)

            ttk.Label(form, text=label).grid(
                row=r * 2,
                column=col,
                sticky="w",
                padx=6,
                pady=(5, 0)
            )

            entry = ttk.Entry(form, width=38)
            entry.grid(
                row=r * 2 + 1,
                column=col,
                sticky="ew",
                padx=6,
                pady=4
            )
            entry.insert(0, str(row.get(key) or ""))
            entries[key] = entry

        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1)

        def save_customer():
            data = {
                key: entry.get().strip()
                for key, entry in entries.items()
            }

            if not data["customer_code"] or not data["customer_name"]:
                messagebox.showwarning(
                    "Required",
                    "Customer code and name are required.",
                    parent=win
                )
                return

            try:
                if customer_id:
                    api_request(
                        f"/customers/{customer_id}",
                        method="PUT",
                        payload=data,
                        token=self.api_token
                    )
                    success_message = "Customer changes saved successfully."
                else:
                    api_request(
                        "/customers",
                        method="POST",
                        payload=data,
                        token=self.api_token
                    )
                    success_message = "Customer added successfully."

                self.refresh_customers()
                win.destroy()
                messagebox.showinfo("Saved", success_message)

            except RuntimeError as err:
                messagebox.showerror(
                    "Customer",
                    str(err),
                    parent=win
                )

        buttons = ttk.Frame(win)
        buttons.pack(fill="x", padx=12, pady=10)

        ttk.Button(
            buttons,
            text="Save Customer",
            command=save_customer
        ).pack(side="left", padx=4)

        ttk.Button(
            buttons,
            text="Cancel",
            command=win.destroy
        ).pack(side="right", padx=4)

    def delete_customer(self):
        if not self._can_perform("delete_customers"):
            messagebox.showerror("Permission Denied", "You do not have permission to delete customers.")
            return
        selected = self.customer_tree.selection()

        if not selected:
            messagebox.showwarning(
                "Select Customer",
                "Select a customer first."
            )
            return

        customer_id = self.customer_tree.item(
            selected[0], "values"
        )[0]

        if not messagebox.askyesno(
            "Confirm Delete",
            "Delete this customer from the customer list? "
            "Existing sales history will remain."
        ):
            return

        try:
            api_request(
                f"/customers/{customer_id}",
                method="DELETE",
                token=self.api_token
            )
            self.refresh_customers()
            messagebox.showinfo(
                "Deleted",
                "Customer deleted successfully."
            )
        except RuntimeError as err:
            messagebox.showerror("Customer", str(err))

    def customer_search_focus_in(self, event=None):
        if self.customer_search.get() == "Search customers by code, name, or contact...":
            self.customer_search.delete(0, "end")

    def customer_search_focus_out(self, event=None):
        if not self.customer_search.get().strip():
            self.customer_search.insert(0, "Search customers by code, name, or contact...")

    def schedule_customer_search(self, event=None):
        pending = getattr(self, "customer_search_after", None)
        if pending:
            try:
                self.root.after_cancel(pending)
            except tk.TclError:
                pass
        self.customer_search_after = self.root.after(350, self.refresh_customers)

    def refresh_customers(self, event=None):
        if not hasattr(self, "customer_tree"):
            return

        self.clear_tree(self.customer_tree)

        term = self.customer_search.get().strip()
        if term.startswith("Search customers"):
            term = ""

        query = urllib.parse.urlencode({"search": term})

        try:
            result = api_request(
                f"/customers?{query}",
                token=self.api_token
            )
        except RuntimeError as err:
            messagebox.showerror("Customers", str(err))
            return

        for row in result.get("customers", []):
            self.customer_tree.insert(
                "",
                "end",
                values=(
                    row["id"],
                    row["customer_code"],
                    row["customer_name"],
                    row["address"],
                    row["contact_number"],
                    row["email"],
                    row["notes"]
                )
            )
    def build_suppliers(self):
        ttk.Label(
            self.suppliers,
            text="Supplier Management",
            font=("Arial", 17, "bold")
        ).pack(anchor="w")

        form = ttk.LabelFrame(
            self.suppliers, text="Register Supplier Details", padding=10
        )
        form.pack(fill="x", pady=10)

        self.supplier_entries = {}

        fields = [
            ("Supplier Code", "code"),
            ("Supplier Name", "name"),
            ("Supplier Address", "address"),
            ("Supplier Phone Number", "phone")
        ]

        for i, (label, key) in enumerate(fields):
            r, col = divmod(i, 2)

            ttk.Label(form, text=label).grid(
                row=r * 2, column=col, sticky="w", padx=5
            )

            entry = ttk.Entry(form, width=35)
            entry.grid(
                row=r * 2 + 1, column=col, padx=5, pady=4
            )

            self.supplier_entries[key] = entry

        ttk.Button(
            form, text="Add Supplier",
            command=self.add_supplier
        ).grid(row=4, column=0, pady=8)

        self.supplier_tree = self.make_tree(
            self.suppliers,
            ("id", "code", "name", "address", "phone"),
            ("ID", "Supplier Code", "Supplier Name",
             "Address", "Phone Number")
        )

        self.refresh_suppliers()

        ttk.Label(
            self.suppliers,
            text="Register and manage your supplier information here."
        ).pack(anchor="w", pady=5)

    def add_supplier(self):
        v = {
            k: e.get().strip()
            for k, e in self.supplier_entries.items()
        }

        if not v["code"] or not v["name"]:
            messagebox.showwarning(
                "Required",
                "Supplier Code and Supplier Name are required."
            )
            return

        try:
            with connect() as c:
                c.execute("""
                    INSERT INTO suppliers
                    (supplier_code, supplier_name, address, phone_number)
                    VALUES (%s, %s, %s, %s)
                """, (v["code"], v["name"], v["address"], v["phone"]))

            for entry in self.supplier_entries.values():
                entry.delete(0, "end")

            self.refresh_suppliers()

            messagebox.showinfo(
                "Saved", "Supplier added successfully."
            )

        except psycopg.IntegrityError:
            messagebox.showerror(
                "Duplicate Supplier",
                "Supplier Code or Supplier Name already exists."
            )

    def refresh_suppliers(self):
        if not hasattr(self, "supplier_tree"):
            return

        tree = self.supplier_tree
        if getattr(self, "_supplier_refreshing", False):
            return

        self._supplier_refreshing = True

        def load_rows():
            try:
                with connect() as c:
                    return c.execute("""
                        SELECT id, supplier_code, supplier_name,
                               address, phone_number
                        FROM suppliers
                        ORDER BY supplier_name
                    """).fetchall()
            except Exception as err:
                return err

        def apply_rows(result):
            self._supplier_refreshing = False
            try:
                if not tree.winfo_exists():
                    return
            except tk.TclError:
                return

            if isinstance(result, Exception):
                messagebox.showerror("Supplier List Error", str(result))
                return

            self.clear_tree(tree)
            for row in result:
                tree.insert("", "end", values=row)

        self._run_po_async(load_rows, apply_rows)

    def build_history(self):

        ttk.Label(self.history, text="Stock Movement History",
                  font=("Arial", 17, "bold")).pack(anchor="w")
        ttk.Label(self.history,
                  text="Records stock received through purchase orders and items released through sales."
                  ).pack(anchor="w", pady=5)
        history_actions = ttk.Frame(self.history)
        history_actions.pack(fill="x", pady=8)

        ttk.Button(
            history_actions, text="Print / Preview History",
            command=lambda: self.preview_report("history")
        ).pack(side="left", padx=5)

        ttk.Button(
            history_actions, text="Export History (CSV)",
            command=lambda: self.export_report("history")
        ).pack(side="left", padx=5)

        self.history_tree = self.make_tree(
            self.history,
            ("id", "date", "code", "part", "type", "qty", "reference", "username"),
            ("ID", "Date", "Part Code", "Part Name", "Movement", "Quantity", "Reference", "User")
        )
        self.history_tree.bind(
            "<Double-1>",
            lambda event: self.root.after_idle(self.view_stock_history_details, event)
        )
        self.refresh_history()

    def view_stock_history_details(self, event=None):
        selected = self.history_tree.selection()
        if not selected:
            return

        movement_id = int(self.history_tree.item(selected[0], "values")[0])

        def load_row():
            try:
                with connect() as c:
                    row = c.execute("""
                        SELECT m.id,m.movement_date,p.code,p.name,m.movement_type,m.quantity,
                               COALESCE(m.reference,''),COALESCE(NULLIF(m.username,''),'Unknown'),
                               COALESCE((SELECT o.supplier FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                               COALESCE((SELECT o.supplier_code FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                               COALESCE((SELECT o.supplier_address FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                               COALESCE((SELECT o.supplier_phone FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                               COALESCE((SELECT o.order_date::text FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                               COALESCE((SELECT o.expected_date::text FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                               COALESCE(m.receipt_id,0),
                               COALESCE((SELECT r.unit_cost FROM receipts r WHERE r.id=m.receipt_id),0),
                               COALESCE((SELECT s.id FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),0),
                               COALESCE((SELECT s.customer_name FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),''),
                               COALESCE((SELECT s.customer_code FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),''),
                               COALESCE((SELECT s.customer_address FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),''),
                               COALESCE((SELECT s.contact_number FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),''),
                               COALESCE((SELECT s.unit_price FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),0),
                               COALESCE((SELECT s.total FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),0)
                        FROM stock_movements m JOIN parts p ON p.id=m.part_id WHERE m.id=%s
                    """, (movement_id,)).fetchone()
            except Exception as err:
                return err

        def apply_row(row):
            if isinstance(row, Exception):
                messagebox.showerror("Stock History Error", str(row))
                return
            if not row:
                return

            labels = ["History ID","Movement Date","Part Code","Part Name","Movement Type","Quantity","Reference","User","Supplier","Supplier Code","Supplier Address","Supplier Phone","P.O. Order Date","P.O. Expected Date","Receipt ID","Receiving Unit Cost (VAT Inclusive)","Sale ID","Customer","Customer Code","Customer Address","Customer Contact","Sales Unit Price","Sales Total"]

            win = tk.Toplevel(self.root)
            win.title(f"Stock History Details - #{movement_id}")
            self.fit_window(win, 760, 720, 680, 560)

            ttk.Label(win,text="Stock Movement Details",font=("Arial",16,"bold")).pack(anchor="w",padx=12,pady=10)
            body = ttk.Frame(win,padding=12)
            body.pack(fill="both",expand=True)

            for i,(label,value) in enumerate(zip(labels,row)):
                ttk.Label(body,text=label,font=("Arial",10,"bold")).grid(row=i,column=0,sticky="nw",padx=6,pady=5)
                ttk.Label(body,text=str(value if value not in (None,"") else "-"),wraplength=470).grid(row=i,column=1,sticky="nw",padx=6,pady=5)

            body.columnconfigure(1,weight=1)
            ttk.Button(win,text="Close",command=win.destroy).pack(pady=10)

        self._run_po_async(load_row, apply_row)

    def refresh_history(self):
        if not hasattr(self, "history_tree"):
            return

        tree = self.history_tree
        if getattr(self, "_history_refreshing", False):
            return

        self._history_refreshing = True

        def load_rows():
            try:
                with connect() as c:
                    return c.execute("""
                        SELECT m.id,m.movement_date,p.code,p.name,m.movement_type,
                               m.quantity,m.reference,
                               COALESCE(NULLIF(m.username,''),'Unknown')
                        FROM stock_movements m
                        JOIN parts p ON p.id=m.part_id
                        ORDER BY m.id DESC
                    """).fetchall()
            except Exception as err:
                return err

        def apply_rows(result):
            self._history_refreshing = False
            try:
                if not tree.winfo_exists():
                    return
            except tk.TclError:
                return

            if isinstance(result, Exception):
                messagebox.showerror("Stock History Error", str(result))
                return

            self.clear_tree(tree)
            for row in result:
                tree.insert("", "end", values=row)

        self._run_po_async(load_rows, apply_rows)

    def _require_admin(self):
        username = getattr(self, "current_username", None)
        token = getattr(self, "api_token", None)
        if not username or not token:
            messagebox.showerror("Administrator Only", "Please sign in again.")
            return False

        try:
            result = api_request("/auth/me", token=token)
        except Exception as err:
            messagebox.showerror(
                "Administrator Check Failed",
                "Could not verify administrator access. Please sign in again.\n\n" + str(err)
            )
            return False

        if not result.get("authenticated") or result.get("username") != username:
            messagebox.showerror("Administrator Only", "Your session is no longer valid. Please sign in again.")
            return False

        actual_role = result.get("role", "User") or "User"
        self.current_role = actual_role
        self.user_permissions = set(result.get("permissions", []))
        if actual_role != "Administrator":
            messagebox.showerror(
                "Administrator Only",
                "This action is restricted to an active Administrator account. Please sign in again if your access was recently changed."
            )
            return False
        return True

    def build_admin_control(self):
        # Scrollable control page: account tools remain visible on short screens.
        shell = ttk.Frame(self.control)
        shell.pack(fill="both", expand=True)
        canvas = tk.Canvas(shell, highlightthickness=0)
        scrollbar = ttk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        content = ttk.Frame(canvas, padding=6)
        content.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window_id, width=e.width))
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        ttk.Label(content, text="Administrator Control", font=("Arial", 18, "bold")).pack(anchor="w", pady=(0, 6))
        ttk.Label(content, text=f"Signed in as: {self.current_username}  |  Role: Administrator").pack(anchor="w", pady=(0, 12))

        account_box = ttk.LabelFrame(content, text="Administrator Account Management", padding=12)
        account_box.pack(fill="x", pady=7)
        ttk.Label(account_box, text=(
            "Select any account and open Manage Access to choose exactly which sections it can use. "
            "Administrators always have full access. The original owner account and the last Administrator are protected."
        ), wraplength=900).pack(anchor="w", pady=(0, 8))
        columns = ("username", "role")
        self.admin_account_tree = ttk.Treeview(account_box, columns=columns, show="headings", height=5, selectmode="browse")
        self.admin_account_tree.heading("username", text="Username")
        self.admin_account_tree.heading("role", text="Role")
        self.admin_account_tree.column("username", width=260, anchor="w")
        self.admin_account_tree.column("role", width=180, anchor="center")
        self.admin_account_tree.pack(fill="x", expand=True, pady=(0, 8))
        self.admin_account_tree.bind("<Double-1>", lambda _event: self.admin_edit_account_permissions())
        ttk.Label(account_box, text="Tip: Double-click a standard User account to open its function-access checklist.", foreground="#475569").pack(anchor="w", pady=(0, 6))
        account_buttons = ttk.Frame(account_box)
        account_buttons.pack(fill="x")
        ttk.Button(account_buttons, text="Add Administrator Account", command=self.admin_add_account).pack(side="left", padx=(0, 6))
        ttk.Button(account_buttons, text="Authorize Selected User", command=lambda: self.admin_change_account_role("Administrator")).pack(side="left", padx=6)
        ttk.Button(account_buttons, text="Revoke Selected Administrator", command=lambda: self.admin_change_account_role("User")).pack(side="left", padx=6)
        ttk.Button(account_buttons, text="Manage Access / Permissions", command=self.admin_edit_account_permissions).pack(side="left", padx=6)
        ttk.Button(account_buttons, text="DELETE SELECTED ACCOUNT", command=self.admin_delete_account).pack(side="left", padx=6)
        password_buttons = ttk.Frame(account_box)
        password_buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(password_buttons, text="Reset Selected Account Password", command=self.admin_reset_account_password).pack(side="left")
        ttk.Label(password_buttons, text="Passwords cannot be viewed; an Administrator can set a new one.", foreground="#475569").pack(side="left", padx=10)
        self.admin_refresh_accounts()

        sales_box = ttk.LabelFrame(content, text="Posted Sales", padding=12)
        sales_box.pack(fill="x", pady=7)
        ttk.Label(sales_box, text="Administrators always have access. They can grant selected user accounts permission to edit and delete released sales, including changing the release date. Deleting a released sale returns its quantities to stock. Existing backup files are never changed.", wraplength=900).pack(anchor="w", pady=(0, 8))
        ttk.Button(sales_box, text="Delete Selected Posted Sale", command=self.admin_delete_sale).pack(anchor="w")

        inv_box = ttk.LabelFrame(content, text="Inventory Used in Transactions", padding=12)
        inv_box.pack(fill="x", pady=7)
        ttk.Label(inv_box, text="Administrators always have access. They can grant selected users separate permissions to edit existing inventory items and archive inventory. Archiving preserves linked history.", wraplength=900).pack(anchor="w", pady=(0, 8))
        ttk.Button(inv_box, text="Archive Selected Inventory Item", command=self.delete_part).pack(side="left", padx=(0, 8))


    def admin_refresh_accounts(self):
        if not self._require_admin() or not hasattr(self, "admin_account_tree"):
            return
        try:
            result = api_request("/admin/accounts", token=self.api_token)
            accounts = result.get("accounts", [])
            if not isinstance(accounts, list):
                raise RuntimeError("The server returned an invalid account list.")

            tree = self.admin_account_tree
            for item in tree.get_children():
                tree.delete(item)
            for account in accounts:
                username = account.get("username")
                role = account.get("role", "User") or "User"
                if username:
                    tree.insert("", "end", iid=username, values=(username, role))
        except Exception as err:
            messagebox.showerror("Account List Error", str(err), parent=self.root)

    def admin_reset_account_password(self):
        if not self._require_admin():
            return
        username = self._selected_admin_account()
        if not username:
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("Reset Account Password")
        self.fit_window(dialog, 410, 310, 370, 290)
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        box = ttk.Frame(dialog, padding=18)
        box.pack(fill="both", expand=True)
        ttk.Label(box, text="Reset Account Password", font=("Arial", 14, "bold")).pack(anchor="w", pady=(0, 6))
        ttk.Label(box, text=f"Selected account: {username}").pack(anchor="w", pady=(0, 10))
        ttk.Label(box, text="New password (at least 10 characters)").pack(anchor="w")
        new_password_entry = ttk.Entry(box, width=38, show="*")
        new_password_entry.pack(fill="x", pady=(3, 9))
        ttk.Label(box, text="Confirm new password").pack(anchor="w")
        confirm_password_entry = ttk.Entry(box, width=38, show="*")
        confirm_password_entry.pack(fill="x", pady=(3, 8))

        show_new_password = tk.BooleanVar(value=False)
        def toggle_reset_password_visibility():
            mask = "" if show_new_password.get() else "*"
            new_password_entry.configure(show=mask)
            confirm_password_entry.configure(show=mask)

        ttk.Checkbutton(
            box,
            text="Show password while typing",
            variable=show_new_password,
            command=toggle_reset_password_visibility
        ).pack(anchor="w", pady=(0, 10))

        def save_new_password():
            if not self._require_admin():
                dialog.destroy()
                return
            new_password = new_password_entry.get()
            confirm_password = confirm_password_entry.get()
            if len(new_password) < 10:
                messagebox.showwarning("Weak Password", "The new password must have at least 10 characters.", parent=dialog)
                return
            if new_password != confirm_password:
                messagebox.showerror("Password Mismatch", "The passwords do not match.", parent=dialog)
                return
            if not messagebox.askyesno(
                "Confirm Password Reset",
                f"Set a new password for account '{username}'? The old password will no longer work.",
                parent=dialog
            ):
                return
            try:
                api_request(
                    f"/admin/accounts/{urllib.parse.quote(username, safe='')}/password",
                    method="PUT",
                    payload={"password": new_password},
                    token=self.api_token
                )
                # If this same account is remembered on this Windows profile, remove the stale saved login.
                if LOGIN_FILE.exists():
                    try:
                        saved = LOGIN_FILE.read_bytes()
                        saved_username = saved.split(b"\n", 1)[0].decode("utf-8")
                        if saved_username == username:
                            LOGIN_FILE.unlink()
                    except Exception:
                        pass
                messagebox.showinfo(
                    "Password Reset",
                    f"A new password has been set for '{username}'. Give the new password to that account holder securely.",
                    parent=dialog
                )
                dialog.destroy()
            except Exception as err:
                if str(err) == "Account not found.":
                    messagebox.showerror(
                        "Account Not Found",
                        "This account no longer exists. Refresh the account list and try again.",
                        parent=dialog
                    )
                    dialog.destroy()
                    self.admin_refresh_accounts()
                else:
                    messagebox.showerror(
                        "Reset Failed",
                        f"Could not reset the password: {err}",
                        parent=dialog
                    )

        buttons = ttk.Frame(box)
        buttons.pack(fill="x", pady=(4, 0))
        ttk.Button(buttons, text="Save New Password", command=save_new_password).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(0, 8))
        new_password_entry.focus_set()

    def admin_add_account(self):
        if not self._require_admin():
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Add Administrator Account")
        self.fit_window(dialog, 390, 330, 350, 300)
        dialog.transient(self.root)
        dialog.grab_set()
        box = ttk.Frame(dialog, padding=18)
        box.pack(fill="both", expand=True)
        ttk.Label(box, text="Create Administrator Account", font=("Arial", 14, "bold")).pack(anchor="w", pady=(0, 12))
        ttk.Label(box, text="Username (at least 3 characters)").pack(anchor="w")
        username_entry = ttk.Entry(box, width=38)
        username_entry.pack(fill="x", pady=(3, 9))
        ttk.Label(box, text="Password (at least 10 characters)").pack(anchor="w")
        password_entry = ttk.Entry(box, width=38, show="*")
        password_entry.pack(fill="x", pady=(3, 9))
        ttk.Label(box, text="Confirm password").pack(anchor="w")
        confirm_entry = ttk.Entry(box, width=38, show="*")
        confirm_entry.pack(fill="x", pady=(3, 12))

        def create():
            if not self._require_admin():
                dialog.destroy()
                return
            username = username_entry.get().strip()
            password = password_entry.get()
            confirm = confirm_entry.get()
            if len(username) < 3:
                messagebox.showwarning("Invalid Username", "Username must have at least 3 characters.", parent=dialog)
                return
            if len(username) > 100:
                messagebox.showwarning("Invalid Username", "Username cannot exceed 100 characters.", parent=dialog)
                return
            if len(password) < 10:
                messagebox.showwarning("Weak Password", "Password must have at least 10 characters.", parent=dialog)
                return
            if password != confirm:
                messagebox.showerror("Password Mismatch", "The passwords do not match.", parent=dialog)
                return
            try:
                api_request(
                    "/admin/accounts",
                    method="POST",
                    payload={"username": username, "password": password},
                    token=self.api_token
                )
                self.admin_refresh_accounts()
                messagebox.showinfo(
                    "Administrator Created",
                    f"Administrator account '{username}' was created successfully.",
                    parent=dialog
                )
                dialog.destroy()
            except Exception as err:
                detail = str(err)
                if "already exists" in detail.lower():
                    messagebox.showerror("Username Already Exists", "Choose a different username.", parent=dialog)
                else:
                    messagebox.showerror("Create Failed", f"Could not create the account: {detail}", parent=dialog)

        ttk.Button(box, text="Create Administrator", command=create).pack(anchor="e")
        username_entry.focus_set()

    def admin_change_account_role(self, new_role):
        if not self._require_admin():
            return
        selected = self.admin_account_tree.selection() if hasattr(self, "admin_account_tree") else ()
        if not selected:
            messagebox.showwarning("Select Account", "Select an account from the list first.")
            return

        username = selected[0]
        values = self.admin_account_tree.item(username, "values")
        old_role = values[1] if len(values) > 1 else "User"

        if old_role == new_role:
            messagebox.showinfo("No Change", f"{username} already has the {new_role} role.")
            return

        if new_role != "Administrator":
            protected_owner = self.get_setting("protected_admin_username", "")
            if username == protected_owner:
                messagebox.showerror(
                    "Protected Owner Account",
                    "The original protected Administrator account cannot be downgraded."
                )
                return
            if username == self.current_username:
                messagebox.showerror(
                    "Account Protected",
                    "You cannot revoke Administrator access from the account currently signed in."
                )
                return

        if not messagebox.askyesno(
            "Confirm Role Change",
            f"Change {username} from {old_role} to {new_role}?",
            parent=self.root
        ):
            return

        try:
            api_request(
                f"/admin/accounts/{urllib.parse.quote(username, safe='')}/role",
                method="PUT",
                payload={"role": new_role},
                token=self.api_token
            )
            self.admin_refresh_accounts()
            messagebox.showinfo("Account Updated", f"{username} is now {new_role}.")
        except Exception as err:
            detail = str(err)
            if detail == "Account not found.":
                messagebox.showerror(
                    "Account Not Found",
                    "This account no longer exists. Refresh the account list and try again.",
                    parent=self.root
                )
                self.admin_refresh_accounts()
            else:
                messagebox.showerror(
                    "Update Failed",
                    f"Could not update the account: {detail}",
                    parent=self.root
                )

    def _selected_admin_account(self):
        selected = self.admin_account_tree.selection() if hasattr(self, "admin_account_tree") else ()
        if not selected:
            messagebox.showwarning("Select Account", "Select an account from the list first.")
            return None
        return selected[0]

    def admin_edit_account_permissions(self):
        if not self._require_admin():
            return
        username = self._selected_admin_account()
        if not username:
            return

        try:
            result = api_request(
                f"/admin/accounts/{urllib.parse.quote(username, safe='')}/permissions",
                token=self.api_token
            )
        except Exception as err:
            if str(err) == "Account not found.":
                messagebox.showerror("Account Not Found", "Refresh the account list and try again.")
                self.admin_refresh_accounts()
            else:
                messagebox.showerror("Permission Load Error", str(err), parent=self.root)
            return

        if result.get("username") != username:
            messagebox.showerror("Permission Load Error", "The server returned permissions for a different account.", parent=self.root)
            return

        role = result.get("role", "User") or "User"
        if role == "Administrator":
            messagebox.showinfo("Administrator Full Access", f"{username} is an Administrator. Administrator accounts always have full access. Revoke Administrator status first if you want to set limited access.")
            return

        current_permissions = result.get("permissions", {})
        if not isinstance(current_permissions, dict):
            messagebox.showerror("Permission Load Error", "The server returned an invalid permissions list.", parent=self.root)
            return

        dialog = tk.Toplevel(self.root)
        dialog.title(f"Manage Access - {username}")
        self.fit_window(dialog, 480, 590, 420, 480)
        dialog.transient(self.root)
        dialog.grab_set()
        box = ttk.Frame(dialog, padding=18)
        box.pack(fill="both", expand=True)
        ttk.Label(box, text=f"FUNCTION ACCESS: {username}", font=("Arial", 15, "bold")).pack(anchor="w", pady=(0, 5))
        ttk.Label(box, text="Check only the sections this account is allowed to open.").pack(anchor="w", pady=(0, 10))
        vars_by_key = {}
        # Independently scrollable permission list
        permission_area = ttk.Frame(box)
        permission_area.pack(fill="both", expand=True)

        permission_canvas = tk.Canvas(
            permission_area, highlightthickness=0, height=260
        )
        permission_scrollbar = ttk.Scrollbar(
            permission_area, orient="vertical",
            command=permission_canvas.yview
        )
        permission_canvas.configure(
            yscrollcommand=permission_scrollbar.set
        )

        permission_scrollbar.pack(side="right", fill="y")
        permission_canvas.pack(side="left", fill="both", expand=True)

        permission_list = ttk.Frame(permission_canvas)
        permission_window = permission_canvas.create_window(
            (0, 0), window=permission_list, anchor="nw"
        )

        permission_list.bind(
            "<Configure>",
            lambda _e: permission_canvas.configure(
                scrollregion=permission_canvas.bbox("all")
            )
        )
        permission_canvas.bind(
            "<Configure>",
            lambda e: permission_canvas.itemconfigure(
                permission_window, width=e.width
            )
        )

        for key, label in self.PERMISSION_LABELS:
            var = tk.BooleanVar(value=bool(current_permissions.get(key, False)))
            vars_by_key[key] = var
            ttk.Checkbutton(
                permission_list, text=label, variable=var
            ).pack(anchor="w", pady=4)

        def set_all(value):
            for var in vars_by_key.values():
                var.set(value)
        quick = ttk.Frame(box)
        quick.pack(fill="x", pady=(10, 8))
        ttk.Button(quick, text="FULL ACCESS", command=lambda: set_all(True)).pack(side="left", padx=(0, 8))
        ttk.Button(quick, text="LIMITED / CLEAR ALL", command=lambda: set_all(False)).pack(side="left")

        def save_permissions():
            if not self._require_admin():
                dialog.destroy()
                return
            try:
                permissions = {
                    key: bool(var.get())
                    for key, var in vars_by_key.items()
                }
                api_request(
                    f"/admin/accounts/{urllib.parse.quote(username, safe='')}/permissions",
                    method="PUT",
                    payload={"permissions": permissions},
                    token=self.api_token
                )
                if username == self.current_username:
                    self.user_permissions = self._load_user_permissions(username)
                    messagebox.showinfo("Access Updated", "Your access changes are saved. They will fully apply after you log out and sign in again.", parent=dialog)
                else:
                    messagebox.showinfo("Access Updated", f"Permissions for {username} have been saved.", parent=dialog)
                dialog.destroy()
                self.admin_refresh_accounts()
            except Exception as err:
                messagebox.showerror("Save Failed", f"Could not save permissions: {err}", parent=dialog)

        ttk.Button(box, text="SAVE ACCESS PERMISSIONS", command=save_permissions).pack(anchor="e", pady=(10, 0))
    def admin_delete_account(self):
        if not self._require_admin():
            return
        username = self._selected_admin_account()
        if not username:
            return

        if username == self.current_username:
            messagebox.showerror(
                "Account Protected",
                "You cannot delete the account currently signed in."
            )
            return

        protected_owner = self.get_setting("protected_admin_username", "")
        if username == protected_owner:
            messagebox.showerror(
                "Protected Owner Account",
                "The original protected Administrator account cannot be deleted."
            )
            return

        choice = messagebox.askyesno(
            "Delete Account",
            f"Delete account '{username}' from the active DIS server?\\n\\n"
            "Its permissions will be removed and its name will be anonymized "
            "in stock movement history. Existing backup files will remain unchanged.",
            parent=self.root
        )
        if not choice:
            return

        try:
            api_request(
                f"/admin/accounts/{urllib.parse.quote(username, safe='')}",
                method="DELETE",
                token=self.api_token
            )
            self.admin_refresh_accounts()
            messagebox.showinfo(
                "Account Deleted",
                f"Account '{username}' has been deleted.",
                parent=self.root
            )
        except Exception as err:
            detail = str(err)
            if detail == "Account not found.":
                messagebox.showerror(
                    "Account Not Found",
                    "This account no longer exists. Refresh the account list and try again.",
                    parent=self.root
                )
                self.admin_refresh_accounts()
            else:
                messagebox.showerror(
                    "Delete Failed",
                    f"Could not delete account: {detail}",
                    parent=self.root
                )

    def admin_delete_sale(self):
        if not self._can_perform("delete_posted_sales"):
            messagebox.showerror("Access Denied", "Your account is not authorized to delete released sales.")
            return
        selected = self.sales_tree.selection() if hasattr(self, "sales_tree") else ()
        if not selected:
            messagebox.showwarning("Select Sale", "Select a released sale first.")
            return
        sale_id = self.sales_tree.item(selected[0], "values")[0]
        if not messagebox.askyesno("Confirm Sale Deletion", f"Delete released Sale #{sale_id}?\n\nAll items in this release will be returned to stock. Existing backup files will remain unchanged.", parent=self.root):
            return
        try:
            api_request(f"/sales/{sale_id}", method="DELETE", token=self.api_token)
            self.refresh_sales()
            self.refresh_parts()
            self.refresh_home()
            self.refresh_history()
            self.refresh_report_summary()
            if hasattr(self, "sales_profit_tree"):
                self.refresh_sales_profit_report()
            messagebox.showinfo("Sale Deleted", f"Sale #{sale_id} was deleted and its quantities were returned to stock.")
        except (RuntimeError, ValueError, KeyError, TypeError) as err:
            messagebox.showerror("Delete Failed", str(err))

    def build_settings(self):
        # Put the full settings form in a vertical scroll area so the Save button
        # remains reachable on shorter monitors and with Windows display scaling.
        shell = ttk.Frame(self.settings)
        shell.pack(fill="both", expand=True)
        canvas = tk.Canvas(shell, highlightthickness=0)
        scrollbar = ttk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        content = ttk.Frame(canvas, padding=4)
        content.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas_window = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(canvas_window, width=e.width))
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        ttk.Button(shell, text="Save Dashboard Settings", command=self.save_dashboard_settings).pack(side="bottom", anchor="w", pady=(8, 2))
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units") if self.tabs.select() == str(self.settings) else None)
        ttk.Label(content, text="Dashboard Settings", font=("Arial", 17, "bold")).pack(anchor="w")
        company = ttk.LabelFrame(content, text="Company Information", padding=12)
        company.pack(fill="x", pady=10)
        self.setting_entries = {}
        fields = [
            ("Company Name", "company_name"),
            ("Company Address", "company_address"),
            ("Phone Number", "company_phone"),
            ("Company Details", "company_details"),
        ]
        for i, (label, key) in enumerate(fields):
            row, col = divmod(i, 2)
            ttk.Label(company, text=label).grid(row=row*2, column=col, sticky="w", padx=5, pady=(3, 0))
            entry = ttk.Entry(company, width=48)
            entry.grid(row=row*2+1, column=col, sticky="ew", padx=5, pady=4)
            entry.insert(0, self.get_setting(key, ""))
            self.setting_entries[key] = entry
        company.grid_columnconfigure(0, weight=1)
        company.grid_columnconfigure(1, weight=1)

        categories = ttk.LabelFrame(content, text="Inventory Categories", padding=12)
        categories.pack(fill="x", pady=10)
        ttk.Label(categories, text="Enter one inventory category per line. These options will appear in the Inventory Category list.").pack(anchor="w")
        self.category_list_text = tk.Text(categories, height=4, width=70, wrap="word")
        self.category_list_text.pack(fill="x", pady=5)
        self.category_list_text.insert("1.0", self.get_setting("inventory_categories", "Automotive parts\nMaintenance parts\nEquipment parts"))

        pricing = ttk.LabelFrame(content, text="Inventory Markup", padding=12)
        pricing.pack(fill="x", pady=10)
        ttk.Label(pricing, text="Default Markup Percentage (%)").grid(row=0, column=0, sticky="w", padx=5)
        self.global_markup_entry = ttk.Entry(pricing, width=18)
        self.global_markup_entry.grid(row=1, column=0, sticky="w", padx=5, pady=4)
        self.global_markup_entry.insert(0, self.get_setting("global_markup_percent", "0"))
        ttk.Label(pricing, text="VAT Rate (%)").grid(row=0, column=1, sticky="w", padx=12)
        self.vat_percent_entry = ttk.Entry(pricing, width=18)
        self.vat_percent_entry.grid(row=1, column=1, sticky="w", padx=12, pady=4)
        self.vat_percent_entry.insert(0, self.get_setting("vat_percent", "12"))
        ttk.Label(
            pricing,
            text="Inventory cost with VAT is taken from the latest Receiving unit cost. "
                 "Cost without VAT is calculated by dividing cost with VAT by (1 + VAT rate). "
                 "Selling price is cost with VAT plus markup. Global markup applies to items "
                 "set to Use Global Markup; Individual Markup overrides it. Manual Price uses the exact amount entered on the part record.",
            wraplength=850, foreground="#3B6D91"
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=5, pady=6)

    def save_dashboard_settings(self):
        try:
            markup = float(self.global_markup_entry.get().strip() or 0)
            vat_percent = float(self.vat_percent_entry.get().strip() or 0)
            if not math.isfinite(markup) or markup < 0:
                raise ValueError("Markup percentage must be a valid non-negative number.")
            if not math.isfinite(vat_percent) or vat_percent < 0 or vat_percent > 100:
                raise ValueError("VAT percentage must be between 0 and 100.")

            categories = [
                line.strip()
                for line in self.category_list_text.get("1.0", "end").splitlines()
                if line.strip()
            ]
            categories = list(dict.fromkeys(categories))
            if not categories:
                raise ValueError("Enter at least one inventory category.")

            settings = {
                key: entry.get().strip()
                for key, entry in self.setting_entries.items()
            }
            settings.update({
                "global_markup_percent": str(markup),
                "vat_percent": str(vat_percent),
                "inventory_categories": "\n".join(categories),
            })

            api_request(
                "/settings",
                method="PUT",
                payload={"settings": settings},
                token=self.api_token
            )
            self._settings_cache.update(settings)

            if hasattr(self, "category"):
                self.category.configure(values=self.get_inventory_categories())
            self.refresh_parts()
            if hasattr(self, "sale_fields"):
                self.fill_sale_price()
            if hasattr(self, "co_fields"):
                self.fill_customer_order_price()
            messagebox.showinfo(
                "Settings Saved",
                "Company information, VAT, and markup settings were saved."
            )
        except ValueError as e:
            messagebox.showerror("Invalid Pricing Setting", str(e))
        except Exception as e:
            messagebox.showerror("Settings Save Failed", str(e))

    def build_reports(self):
        ttk.Label(self.reports, text="Reports Center",
                  font=("Arial", 17, "bold")).pack(anchor="w", pady=(0, 8))
        ttk.Label(self.reports,
                  text="Select a report to open its viewing window. Report records will appear only after you open a report.",
                  wraplength=1100).pack(anchor="w", pady=(0, 12))

        report_box = ttk.LabelFrame(self.reports, text="Available Reports", padding=12)
        report_box.pack(fill="x", anchor="nw", pady=5)

        report_buttons = [
            ("Inventory Report", "inventory"),
            ("Purchase Orders Report", "orders"),
            ("Sales Report", "sales"),
            ("Sales Profit Report", "sales_profit"),
            ("Customer Orders Report", "customer_orders"),
            ("Stock History Report", "history"),
        ]
        for index, (label, report_type) in enumerate(report_buttons):
            button = ttk.Button(report_box, text=label,
                command=lambda kind=report_type: self.preview_report(kind))
            button.grid(row=index // 2, column=index % 2, sticky="ew",
                        padx=6, pady=6, ipadx=12, ipady=8)

        report_box.columnconfigure(0, weight=1)
        report_box.columnconfigure(1, weight=1)

        actions = ttk.Frame(self.reports)
        actions.pack(fill="x", anchor="nw", pady=10)
        ttk.Button(actions, text="Customer Sales Report",
                   command=self.open_customer_sales_report).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Backup Database",
                   command=self.backup_database).pack(side="left")

    def sales_profit_query(self):
        return """SELECT COALESCE(NULLIF(s.sale_group,0),s.id) AS sale_id,
                         s.release_date,s.customer_name,COALESCE(s.payment_type,'Unspecified'),p.code,p.name,s.quantity,
                         COALESCE(s.unit_cost_at_sale,p.cost,0) AS unit_cost,
                         s.quantity*COALESCE(s.unit_cost_at_sale,p.cost,0) AS item_cost_total,
                         s.unit_price,s.total,
                         CASE WHEN CAST(COALESCE((SELECT setting_value FROM app_settings WHERE setting_key='vat_percent'),'12') AS REAL) >= 0
                              THEN s.total*CAST(COALESCE((SELECT setting_value FROM app_settings WHERE setting_key='vat_percent'),'12') AS REAL)
                                   /(100.0+CAST(COALESCE((SELECT setting_value FROM app_settings WHERE setting_key='vat_percent'),'12') AS REAL))
                              ELSE 0 END AS vat_included,
                         s.total-(s.quantity*COALESCE(s.unit_cost_at_sale,p.cost,0)) AS gross_profit,
                         p.stock AS remaining_stock,
                         CASE WHEN s.unit_cost_at_sale IS NULL THEN 'Estimated (older sale)' ELSE 'Recorded at sale' END AS cost_basis
                  FROM sales s JOIN parts p ON p.id=s.part_id
                  ORDER BY s.release_date DESC,s.id DESC"""

    def refresh_sales_profit_report(self):
        if not self._can_access("sales"):
            if hasattr(self, "sales_profit_tree"):
                self.clear_tree(self.sales_profit_tree)
            if hasattr(self, "sales_profit_totals"):
                self.sales_profit_totals.config(text="Sales report access requires the Sales permission.")
            return
        if not hasattr(self, "sales_profit_tree"):
            return
        self.clear_tree(self.sales_profit_tree)
        try:
            with connect() as c:
                rows = c.execute(self.sales_profit_query()).fetchall()
                totals = c.execute("""SELECT COALESCE(SUM(s.quantity),0),
                    COALESCE(SUM(s.quantity*COALESCE(s.unit_cost_at_sale,p.cost,0)),0),
                    COALESCE(SUM(s.total),0),
                    COALESCE(SUM(s.total*CAST(COALESCE((SELECT setting_value FROM app_settings WHERE setting_key='vat_percent'),'12') AS REAL)/(100.0+CAST(COALESCE((SELECT setting_value FROM app_settings WHERE setting_key='vat_percent'),'12') AS REAL))),0),
                    COALESCE(SUM(s.total-s.quantity*COALESCE(s.unit_cost_at_sale,p.cost,0)),0)
                    FROM sales s JOIN parts p ON p.id=s.part_id""").fetchone()
            for r in rows:
                values = (r[0], r[1], r[2], r[3], r[4], r[5], r[6],
                          f"PHP {float(r[7] or 0):,.2f}", f"PHP {float(r[8] or 0):,.2f}",
                          f"PHP {float(r[9] or 0):,.2f}", f"PHP {float(r[10] or 0):,.2f}",
                          f"PHP {float(r[11] or 0):,.2f}", f"PHP {float(r[12] or 0):,.2f}",
                          r[13], r[14])
                self.sales_profit_tree.insert("", "end", values=values)
            vat_rate = float(self.get_setting("vat_percent", "12") or 0)
            self.sales_profit_totals.config(text=(
                f"TOTALS  |  Qty Sold: {int(totals[0] or 0):,}  |  Item Cost: PHP {float(totals[1] or 0):,.2f}  |  "
                f"Sales Income: PHP {float(totals[2] or 0):,.2f}  |  VAT Included ({vat_rate:g}%): PHP {float(totals[3] or 0):,.2f}  |  "
                f"Gross Profit: PHP {float(totals[4] or 0):,.2f}"
            ))
        except psycopg.Error as e:
            messagebox.showerror("Sales Report Error", str(e))

    def refresh_report_summary(self):
        if not hasattr(self, "report_summary"):
            return
        for child in self.report_summary.winfo_children():
            child.destroy()
        has_inventory = self._can_access("inventory")
        has_sales = self._can_access("sales")
        summary_parts = []
        if has_inventory:
            with connect() as c:
                part_count = c.execute("SELECT COUNT(*) FROM parts").fetchone()[0]
                stock_units = c.execute("SELECT COALESCE(SUM(stock),0) FROM parts").fetchone()[0]
                stock_value = c.execute("SELECT COALESCE(SUM(stock*cost),0) FROM parts").fetchone()[0]
                low_stock = c.execute("SELECT COUNT(*) FROM parts WHERE stock<=reorder_level").fetchone()[0]
            summary_parts.extend([
                f"Parts: {part_count}",
                f"Total Units: {stock_units}",
                f"Inventory Cost Value: PHP {stock_value:,.2f}",
                f"Low Stock: {low_stock}"
            ])
        if has_sales:
            with connect() as c:
                sales_total = c.execute("SELECT COALESCE(SUM(total),0) FROM sales").fetchone()[0]
            summary_parts.append(f"Recorded Sales: PHP {sales_total:,.2f}")
        text = "     ".join(summary_parts) if summary_parts else "No summary data available for your assigned permissions."
        ttk.Label(self.report_summary, text=text, font=("Arial", 11, "bold"), wraplength=1100).pack(anchor="w")
        if has_sales and hasattr(self, "sales_profit_tree"):
            self.refresh_sales_profit_report()

    def print_report_html(self, title, headers, rows):
        """Create a print-friendly HTML report and open it in the default browser."""
        import html
        import tempfile
        import webbrowser
        table_head = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
        table_rows = "".join("<tr>" + "".join(f"<td>{html.escape(str(v if v is not None else ''))}</td>" for v in row) + "</tr>" for row in rows)
        document = f"""<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>
        <style>body{{font-family:Arial,sans-serif;margin:20px;color:#111}}h1{{text-align:center;font-size:20px}}
        table{{border-collapse:collapse;width:100%;font-size:10pt}}th,td{{border:1px solid #777;padding:5px;text-align:left;word-break:break-word}}
        th{{background:#eee}}@media print{{button{{display:none}}body{{margin:10mm}}}}</style></head>
        <body><button onclick='window.print()'>Print</button><h1>{html.escape(title)}</h1>
        <table><thead><tr>{table_head}</tr></thead><tbody>{table_rows}</tbody></table></body></html>"""
        fd, path = tempfile.mkstemp(prefix="AH_report_", suffix=".html")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(document)
        webbrowser.open(Path(path).as_uri())

    def preview_report(self, report_type):
        """Show a report on screen; exporting is offered only from its preview."""
        self.export_report(report_type, preview_only=True)

    def export_report(self, report_type, preview_only=False):
        import csv
        from tkinter import filedialog
        permission_by_report = {"inventory":"inventory", "orders":"orders", "sales":"sales", "sales_profit":"sales", "customer_orders":"customer_orders", "history":"history"}
        required_permission = permission_by_report.get(report_type)
        if not required_permission or not self._can_access(required_permission):
            messagebox.showerror("Access Denied", "You do not have permission to view this report.")
            return
        queries = {
            "inventory": ("""SELECT p.code,p.name,p.category,p.unit,p.stock,p.reorder_level,
                                ROUND((p.cost / (1 + CAST(COALESCE((SELECT setting_value FROM app_settings WHERE setting_key='vat_percent'),'12') AS REAL) / 100.0))::numeric, 2) AS cost_without_vat,
                                p.cost AS cost_with_vat,
                                CASE WHEN p.pricing_mode='manual' THEN 'manual' ELSE p.markup_mode END AS markup_type,
                                CASE WHEN p.pricing_mode='manual' THEN NULL
                                     WHEN p.markup_mode='individual' AND p.markup_percent IS NOT NULL THEN p.markup_percent
                                     ELSE CAST(COALESCE((SELECT setting_value FROM app_settings WHERE setting_key='global_markup_percent'),'0') AS REAL) END AS effective_markup,
                                CASE WHEN p.pricing_mode='manual' THEN p.selling_price
                                     ELSE ROUND((p.cost * (1 + (CASE WHEN p.markup_mode='individual' AND p.markup_percent IS NOT NULL
                                          THEN p.markup_percent
                                          ELSE CAST(COALESCE((SELECT setting_value FROM app_settings WHERE setting_key='global_markup_percent'),'0') AS REAL)
                                     END) / 100.0))::numeric, 2) END AS selling_price
                         FROM parts p ORDER BY p.name""",
                          ["Part Code","Part Name","Category","Unit","Stock","Reorder Level","Cost Without VAT","Cost With VAT","Markup Type","Effective Markup %","Selling Price"]),
            "orders": ("""SELECT o.po,p.code,p.name,COALESCE(o.supplier,''),
                                COALESCE(o.supplier_code,''),COALESCE(o.supplier_address,''),COALESCE(o.supplier_phone,''),
                                o.qty_ordered,o.qty_received,o.qty_ordered-o.qty_received,
                                COALESCE(o.unit_cost,0),o.qty_ordered*COALESCE(o.unit_cost,0),
                                SUM(o.qty_ordered*COALESCE(o.unit_cost,0)) OVER (PARTITION BY o.po),
                                COALESCE(o.order_date::text,''),COALESCE(o.expected_date::text,''),
                                CASE WHEN o.sent=1 THEN 'Sent' WHEN o.confirmed=1 THEN 'Confirmed - Not Sent' ELSE 'Unconfirmed Draft' END
                         FROM orders o JOIN parts p ON p.id=o.part_id ORDER BY o.id DESC""",
                       ["PO Number","Part Code","Part Name","Supplier","Supplier Code","Supplier Address","Supplier Phone","Ordered","Received","Balance","Unit Cost (PHP, VAT Inclusive)","Line Total (PHP)","P.O. Total (PHP)","Order Date","Expected Date","P.O. Status"]),
            "sales": ("""SELECT s.id,s.release_date,s.customer_name,s.customer_code,s.customer_address,
                                s.contact_number,s.payment_type,p.code,p.name,s.quantity,s.unit_price,s.total
                         FROM sales s JOIN parts p ON p.id=s.part_id ORDER BY s.id DESC""",
                      ["Sale ID","Date","Customer","Customer Code","Address","Contact","Payment Type","Part Code","Part Name","Quantity","Unit Price","Total"]),
            "sales_profit": (self.sales_profit_query(),
                      ["Sale ID","Date","Customer","Payment Type","Part Code","Part Name","Qty Sold","Unit Cost (PHP)","Item Cost Total (PHP)","Unit Sales Price (PHP)","Sales Total (PHP)","VAT Included (PHP)","Gross Profit (PHP)","Remaining Stock","Cost Basis"]),
            "customer_orders": ("""SELECT o.id,o.order_date,o.customer_code,o.customer_name,o.customer_address,o.contact_number,p.code,p.name,o.quantity,o.unit_price,o.total,o.status FROM customer_orders o JOIN parts p ON p.id=o.part_id ORDER BY o.id DESC""",
                      ["Order ID","Date","Customer Code","Customer","Address","Contact","Part Code","Part Name","Quantity","Unit Price","Total","Status"]),
            "history": ("""SELECT m.id,m.movement_date,p.code,p.name,m.movement_type,m.quantity,
                                  m.reference,COALESCE(NULLIF(m.username,''),'Unknown'),
                                  COALESCE((SELECT o.supplier FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                                  COALESCE((SELECT o.supplier_code FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                                  COALESCE((SELECT o.supplier_address FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                                  COALESCE((SELECT o.supplier_phone FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                                  COALESCE((SELECT o.order_date::text FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                                  COALESCE((SELECT o.expected_date::text FROM orders o WHERE m.reference='PO '||o.po AND o.part_id=m.part_id ORDER BY o.id DESC LIMIT 1),''),
                                  COALESCE(m.receipt_id,0),
                                  COALESCE((SELECT r.unit_cost FROM receipts r WHERE r.id=m.receipt_id),0),
                                  COALESCE((SELECT s.id FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),0),
                                  COALESCE((SELECT s.customer_name FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),''),
                                  COALESCE((SELECT s.customer_code FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),''),
                                  COALESCE((SELECT s.customer_address FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),''),
                                  COALESCE((SELECT s.contact_number FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),''),
                                  COALESCE((SELECT s.unit_price FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),0),
                                  COALESCE((SELECT s.total FROM sales s WHERE m.reference='SALE '||s.id LIMIT 1),0)
                           FROM stock_movements m JOIN parts p ON p.id=m.part_id ORDER BY m.id DESC""",
                        ["ID","Date","Part Code","Part Name","Movement","Quantity","Reference","User","Supplier","Supplier Code","Supplier Address","Supplier Phone","P.O. Order Date","P.O. Expected Date","Receipt ID","Receiving Unit Cost (VAT Inclusive)","Sale ID","Customer","Customer Code","Customer Address","Customer Contact","Sales Unit Price","Sales Total"])
        }
        try:
            query, headers = queries[report_type]
            with connect() as c:
                rows = c.execute(query).fetchall()

            if preview_only:
                preview = tk.Toplevel(self.root)
                preview.title(f"{report_type.replace('_', ' ').title()} - Report Preview")
                preview.geometry("1200x650")
                preview.transient(self.root)
                ttk.Label(preview, text=f"{report_type.replace('_', ' ').title()} Report Preview",
                          font=("Arial", 15, "bold")).pack(anchor="w", padx=12, pady=10)
                ttk.Label(preview, text=f"Records: {len(rows)}  |  Review the details below before exporting.").pack(anchor="w", padx=12, pady=(0, 8))
                table_frame = ttk.Frame(preview)
                table_frame.pack(fill="both", expand=True, padx=12, pady=6)
                tree = ttk.Treeview(table_frame, columns=[f"c{i}" for i in range(len(headers))],
                                    show="headings")
                ybar = ttk.Scrollbar(table_frame, orient="vertical", command=tree.yview)
                xbar = ttk.Scrollbar(table_frame, orient="horizontal", command=tree.xview)
                tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
                tree.grid(row=0, column=0, sticky="nsew")
                ybar.grid(row=0, column=1, sticky="ns")
                xbar.grid(row=1, column=0, sticky="ew")
                table_frame.rowconfigure(0, weight=1)
                table_frame.columnconfigure(0, weight=1)
                for i, heading in enumerate(headers):
                    col = f"c{i}"
                    tree.heading(col, text=heading)
                    tree.column(col, width=max(110, min(220, len(str(heading)) * 10)), minwidth=80, stretch=True)
                for row in rows:
                    tree.insert("", "end", values=tuple(row))
                footer = ttk.Frame(preview)
                footer.pack(fill="x", padx=12, pady=10)
                ttk.Button(footer, text="Close", command=preview.destroy).pack(side="right", padx=5)
                ttk.Button(footer, text="Print Report",
                           command=lambda: self.print_report_html(f"{report_type.replace('_', ' ').title()} Report", headers, rows)).pack(side="right", padx=5)
                ttk.Button(footer, text="Export to Excel (CSV)",
                           command=lambda: self.export_report(report_type)).pack(side="right", padx=5)
                return

            path = filedialog.asksaveasfilename(
                defaultextension=".csv",
                initialfile=f"AH_{report_type}_report_{date.today().isoformat()}.csv",
                filetypes=[("Excel-compatible CSV", "*.csv")]
            )
            if not path:
                return
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                writer.writerows(rows)
            messagebox.showinfo("Export Complete", f"Report saved to:\n{path}")
        except (OSError, psycopg.Error) as e:
            messagebox.showerror("Report Error", str(e))

    def open_customer_sales_report(self):
        """Open customer sales report preview with date, customer and item filters."""
        if not self._can_access("sales"):
            messagebox.showerror("Access Denied", "You do not have permission to view customer sales reports.")
            return
        win = tk.Toplevel(self.root)
        win.title("Customer Sales Report")
        self.fit_window(win, 1050, 640, 900, 520)
        win.transient(self.root)

        ttk.Label(win, text="Customer Sales Report", font=("Arial", 16, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        ttk.Label(win, text="Choose a date range, optionally search a customer and/or item, then click View Report. Export is available only after the report is displayed.").pack(anchor="w", padx=12, pady=(0, 8))

        filters = ttk.LabelFrame(win, text="Report Filters", padding=8)
        filters.pack(fill="x", padx=12, pady=5)
        ttk.Label(filters, text="Start Date (YYYY-MM-DD)").grid(row=0, column=0, sticky="w", padx=4)
        start_entry = ttk.Entry(filters, width=16)
        start_entry.insert(0, date.today().replace(day=1).isoformat())
        start_entry.grid(row=1, column=0, sticky="w", padx=4, pady=3)
        ttk.Label(filters, text="End Date (YYYY-MM-DD)").grid(row=0, column=1, sticky="w", padx=4)
        end_entry = ttk.Entry(filters, width=16)
        end_entry.insert(0, date.today().isoformat())
        end_entry.grid(row=1, column=1, sticky="w", padx=4, pady=3)
        ttk.Label(filters, text="Customer from Customer Management (name or code; blank = all)").grid(row=0, column=2, sticky="w", padx=4)
        customer_entry = ttk.Combobox(filters, width=32)
        try:
            with connect() as customer_db:
                customer_choices = customer_db.execute(
                    "SELECT customer_name || ' (' || customer_code || ')' FROM customers ORDER BY LOWER(customer_name)"
                ).fetchall()
            customer_entry.configure(values=[r[0] for r in customer_choices])
        except psycopg.Error:
            customer_entry.configure(values=())
        customer_entry.grid(row=1, column=2, sticky="ew", padx=4, pady=3)
        ttk.Label(filters, text="Item from Sales Information (blank = all sold items)").grid(row=0, column=3, sticky="w", padx=4)
        item_entry = ttk.Combobox(filters, width=30)
        item_choice_map = {}
        try:
            with connect() as sales_db:
                sold_items = sales_db.execute("""SELECT DISTINCT p.code,p.name FROM sales s JOIN parts p ON p.id=s.part_id
                                                  WHERE COALESCE(p.code,'')<>'' OR COALESCE(p.name,'')<>''
                                                  ORDER BY LOWER(p.name),LOWER(p.code)""").fetchall()
            item_choice_map = {f"{code} - {name}": (code, name) for code,name in sold_items}
            item_entry.configure(values=list(item_choice_map.keys()))
        except psycopg.Error:
            item_entry.configure(values=())
        item_entry.grid(row=1, column=3, sticky="ew", padx=4, pady=3)

        def report_customer_search(event=None):
            query = customer_entry.get().strip()
            try:
                with connect() as customer_db:
                    matches = customer_db.execute(
                        "SELECT customer_name || ' (' || customer_code || ')' FROM customers "
                        "WHERE customer_name ILIKE %s OR customer_code ILIKE %s "
                        "ORDER BY LOWER(customer_name) LIMIT 30",
                        (f"%{query}%", f"%{query}%")
                    ).fetchall()
                customer_entry.configure(values=[row[0] for row in matches])
                self.auto_post_combobox(customer_entry)
            except psycopg.Error:
                pass

        def report_item_search(event=None):
            query = item_entry.get().strip()
            try:
                with connect() as sales_db:
                    matches = sales_db.execute(
                        "SELECT DISTINCT p.code,p.name FROM sales s JOIN parts p ON p.id=s.part_id "
                        "WHERE p.code ILIKE %s OR p.name ILIKE %s "
                        "ORDER BY LOWER(p.name),LOWER(p.code) LIMIT 30",
                        (f"%{query}%", f"%{query}%")
                    ).fetchall()
                item_entry.configure(values=[f"{code} - {name}" for code,name in matches])
                self.auto_post_combobox(item_entry)
            except psycopg.Error:
                pass

        customer_entry.bind("<KeyRelease>", report_customer_search)
        item_entry.bind("<KeyRelease>", report_item_search)
        ttk.Label(filters, text="Payment Type").grid(row=0, column=4, sticky="w", padx=4)
        payment_filter = ttk.Combobox(filters, width=12, state="readonly", values=("Both", "Cash", "Credit"))
        payment_filter.set("Both")
        payment_filter.grid(row=1, column=4, sticky="w", padx=4, pady=3)
        filters.columnconfigure(2, weight=1)
        filters.columnconfigure(3, weight=1)

        # Keep the report controls near the top so they remain visible on smaller screens.
        actions = ttk.Frame(win)
        actions.pack(fill="x", padx=12, pady=(6, 4))
        summary_label = ttk.Label(win, text="Enter filters and click Search / View Report.", font=("Arial", 10, "bold"), wraplength=980)
        summary_label.pack(anchor="w", padx=12, pady=5)

        detail_box = ttk.LabelFrame(win, text="Purchase Details", padding=6)
        detail_box.pack(fill="both", expand=True, padx=12, pady=5)
        detail_cols = ("date", "sale", "customer", "code", "item_code", "item", "qty", "price", "total", "payment")
        detail_heads = ("Date", "Sale ID", "Customer", "Customer Code", "Part Code", "Part Name", "Qty", "Unit Price", "Purchase Total", "Payment")
        detail_tree = ttk.Treeview(detail_box, columns=detail_cols, show="headings", height=9)
        for col, heading in zip(detail_cols, detail_heads):
            detail_tree.heading(col, text=heading)
            detail_tree.column(col, width=115 if col not in ("customer", "item") else 165, minwidth=75, stretch=True)
        dy = ttk.Scrollbar(detail_box, orient="vertical", command=detail_tree.yview)
        dx = ttk.Scrollbar(detail_box, orient="horizontal", command=detail_tree.xview)
        detail_tree.configure(yscrollcommand=dy.set, xscrollcommand=dx.set)
        detail_tree.grid(row=0, column=0, sticky="nsew")
        dy.grid(row=0, column=1, sticky="ns")
        dx.grid(row=1, column=0, sticky="ew")
        detail_box.rowconfigure(0, weight=1)
        detail_box.columnconfigure(0, weight=1)

        totals_box = ttk.LabelFrame(win, text="Totals by Customer", padding=6)
        totals_box.pack(fill="both", expand=False, padx=12, pady=5)
        total_cols = ("customer", "code", "transactions", "items", "cash", "credit", "total")
        total_heads = ("Customer", "Customer Code", "Transactions", "Item Units", "Cash Total", "Credit Total", "All Purchases Total")
        totals_tree = ttk.Treeview(totals_box, columns=total_cols, show="headings", height=4)
        for col, heading in zip(total_cols, total_heads):
            totals_tree.heading(col, text=heading)
            totals_tree.column(col, width=155 if col == "customer" else 125, minwidth=85, stretch=True)
        ty = ttk.Scrollbar(totals_box, orient="vertical", command=totals_tree.yview)
        totals_tree.configure(yscrollcommand=ty.set)
        totals_tree.grid(row=0, column=0, sticky="nsew")
        ty.grid(row=0, column=1, sticky="ns")
        totals_box.rowconfigure(0, weight=1)
        totals_box.columnconfigure(0, weight=1)

        report_state = {"detail_rows": [], "detail_headers": list(detail_heads), "summary_rows": [], "summary_headers": list(total_heads), "loaded": False}

        def run_report():
            start_text = start_entry.get().strip()
            end_text = end_entry.get().strip()
            try:
                datetime.strptime(start_text, "%Y-%m-%d")
                datetime.strptime(end_text, "%Y-%m-%d")
            except ValueError:
                messagebox.showerror("Invalid Date", "Please enter dates in YYYY-MM-DD format.", parent=win)
                return
            if start_text > end_text:
                messagebox.showerror("Invalid Date Range", "The start date must be on or before the end date.", parent=win)
                return
            customer_term = customer_entry.get().strip()
            item_term = item_entry.get().strip()
            # Accept either a selected Customer Management display value (Name (Code))
            # or free text searched against the saved customer name/code on sales.
            customer_code_filter = None
            if customer_term.endswith(')') and ' (' in customer_term:
                customer_term, customer_code_filter = customer_term.rsplit(' (', 1)
                customer_code_filter = customer_code_filter[:-1]
            where = ["CAST(s.release_date AS DATE) BETWEEN CAST(%s AS DATE) AND CAST(%s AS DATE)"]
            params = [start_text, end_text]
            if customer_code_filter:
                where.append("(LOWER(s.customer_name) = LOWER(%s) OR LOWER(COALESCE(s.customer_code,'')) = LOWER(%s))")
                params.extend([customer_term, customer_code_filter])
            elif customer_term:
                where.append("(s.customer_name ILIKE %s OR COALESCE(s.customer_code,'') ILIKE %s)")
                params.extend([f"%{customer_term}%", f"%{customer_term}%"])
            if item_term:
                selected_item = item_choice_map.get(item_term)
                if selected_item:
                    where.append("(LOWER(p.code) = LOWER(%s) AND LOWER(p.name) = LOWER(%s))")
                    params.extend(selected_item)
                else:
                    where.append("(p.code ILIKE %s OR p.name ILIKE %s)")
                    params.extend([f"%{item_term}%", f"%{item_term}%"])
            selected_payment = payment_filter.get()
            if selected_payment in ("Cash", "Credit"):
                where.append("COALESCE(NULLIF(s.payment_type,''),'Unspecified') = %s")
                params.append(selected_payment)
            clause = " AND ".join(where)
            detail_query = f"""SELECT s.release_date,s.id,s.customer_name,COALESCE(s.customer_code,''),p.code,p.name,
                                      s.quantity,s.unit_price,s.total,COALESCE(NULLIF(s.payment_type,''),'Unspecified')
                               FROM sales s JOIN parts p ON p.id=s.part_id
                               WHERE {clause}
                               ORDER BY LOWER(s.customer_name),s.release_date,s.id,p.name"""
            summary_query = f"""SELECT s.customer_name,COALESCE(s.customer_code,''),COUNT(DISTINCT COALESCE(NULLIF(s.sale_group,0),s.id)),
                                       COALESCE(SUM(s.quantity),0),
                                       COALESCE(SUM(CASE WHEN s.payment_type='Cash' THEN s.total ELSE 0 END),0),
                                       COALESCE(SUM(CASE WHEN s.payment_type='Credit' THEN s.total ELSE 0 END),0),
                                       COALESCE(SUM(s.total),0)
                                FROM sales s JOIN parts p ON p.id=s.part_id
                                WHERE {clause}
                                GROUP BY s.customer_name,s.customer_code
                                ORDER BY LOWER(s.customer_name)"""
            try:
                with connect() as c:
                    detail_rows = c.execute(detail_query, params).fetchall()
                    summary_rows = c.execute(summary_query, params).fetchall()
            except psycopg.Error as e:
                messagebox.showerror("Customer Report Error", str(e), parent=win)
                return
            for tree in (detail_tree, totals_tree):
                tree.delete(*tree.get_children())
            for row in detail_rows:
                detail_tree.insert("", "end", values=(row[0], row[1], row[2], row[3], row[4], row[5], row[6], f"PHP {float(row[7] or 0):,.2f}", f"PHP {float(row[8] or 0):,.2f}", row[9]))
            for row in summary_rows:
                totals_tree.insert("", "end", values=(row[0], row[1], row[2], row[3], f"PHP {float(row[4] or 0):,.2f}", f"PHP {float(row[5] or 0):,.2f}", f"PHP {float(row[6] or 0):,.2f}"))
            all_total = sum(float(r[6] or 0) for r in summary_rows)
            cash_total = sum(float(r[4] or 0) for r in summary_rows)
            credit_total = sum(float(r[5] or 0) for r in summary_rows)
            summary_label.config(text=(f"Period: {start_text} to {end_text}  |  Payment: {selected_payment}  |  Detail Rows: {len(detail_rows)}  |  "
                                       f"Customers: {len(summary_rows)}  |  Cash: PHP {cash_total:,.2f}  |  "
                                       f"Credit: PHP {credit_total:,.2f}  |  Total Purchases: PHP {all_total:,.2f}"))
            report_state.update({"detail_rows": detail_rows, "summary_rows": summary_rows,
                                 "start": start_text, "end": end_text, "loaded": True})
            export_detail_button.config(state="normal")
            export_summary_button.config(state="normal")
            open_report_preview()

        def open_report_preview():
            if not report_state["loaded"]:
                return
            preview = tk.Toplevel(win)
            preview.title("Customer Sales Report - Preview")
            self.fit_window(preview, 1150, 720, 900, 560)
            preview.transient(win)
            ttk.Label(preview, text="CUSTOMER SALES REPORT", font=("Arial", 16, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
            ttk.Label(preview, text=f"Period: {report_state['start']} to {report_state['end']} | Payment: {payment_filter.get()} | Customers: {len(report_state['summary_rows'])}").pack(anchor="w", padx=12, pady=(0, 6))
            preview_detail_box = ttk.LabelFrame(preview, text="Purchases grouped by customer", padding=5)
            preview_detail_box.pack(fill="both", expand=True, padx=12, pady=5)
            preview_cols = ("date", "sale", "customer", "code", "part", "qty", "price", "total", "payment")
            preview_heads = ("Date", "Sale ID", "Customer", "Customer Code", "Item", "Qty", "Unit Price", "Purchase Total", "Payment")
            pv_tree = ttk.Treeview(preview_detail_box, columns=preview_cols, show="headings")
            for col, head in zip(preview_cols, preview_heads):
                pv_tree.heading(col, text=head)
                pv_tree.column(col, width=120 if col not in ("customer", "part") else 170, minwidth=75, stretch=True)
            pv_y = ttk.Scrollbar(preview_detail_box, orient="vertical", command=pv_tree.yview)
            pv_x = ttk.Scrollbar(preview_detail_box, orient="horizontal", command=pv_tree.xview)
            pv_tree.configure(yscrollcommand=pv_y.set, xscrollcommand=pv_x.set)
            pv_tree.grid(row=0, column=0, sticky="nsew")
            pv_y.grid(row=0, column=1, sticky="ns")
            pv_x.grid(row=1, column=0, sticky="ew")
            preview_detail_box.rowconfigure(0, weight=1); preview_detail_box.columnconfigure(0, weight=1)
            # Display the item lines grouped by customer, followed by a subtotal row
            # for each customer, matching the requested review layout.
            details_by_customer = {}
            for detail in report_state["detail_rows"]:
                details_by_customer.setdefault((detail[2], detail[3]), []).append(detail)
            summary_by_customer = {(row[0], row[1]): row for row in report_state["summary_rows"]}
            for customer_key, summary in summary_by_customer.items():
                customer_name, customer_code = customer_key
                pv_tree.insert("", "end", values=("", "", f"CUSTOMER: {customer_name}", customer_code, "", "", "", "", ""))
                for detail in details_by_customer.get(customer_key, []):
                    pv_tree.insert("", "end", values=(detail[0], detail[1], detail[2], detail[3], f"{detail[4]} - {detail[5]}", detail[6], f"PHP {float(detail[7] or 0):,.2f}", f"PHP {float(detail[8] or 0):,.2f}", detail[9]))
                pv_tree.insert("", "end", values=("", "", f"TOTAL PURCHASES - {customer_name}", customer_code, "", "", "", f"PHP {float(summary[6] or 0):,.2f}", ""))
            totals_box_preview = ttk.LabelFrame(preview, text="Customer totals and grand total", padding=5)
            totals_box_preview.pack(fill="x", padx=12, pady=5)
            totals_preview_cols = ("customer", "code", "transactions", "units", "cash", "credit", "total")
            totals_preview_heads = ("Customer", "Code", "Transactions", "Units", "Cash", "Credit", "Purchases Total")
            totals_preview_tree = ttk.Treeview(totals_box_preview, columns=totals_preview_cols, show="headings", height=min(6, max(2, len(report_state["summary_rows"]))))
            for col, head in zip(totals_preview_cols, totals_preview_heads):
                totals_preview_tree.heading(col, text=head)
                totals_preview_tree.column(col, width=145 if col == "customer" else 110, minwidth=75, stretch=True)
            totals_preview_tree.pack(fill="x")
            for summary in report_state["summary_rows"]:
                totals_preview_tree.insert("", "end", values=(summary[0], summary[1], summary[2], summary[3], f"PHP {float(summary[4] or 0):,.2f}", f"PHP {float(summary[5] or 0):,.2f}", f"PHP {float(summary[6] or 0):,.2f}"))
            grand_total_preview = sum(float(row[6] or 0) for row in report_state["summary_rows"])
            ttk.Label(preview, text=f"GRAND TOTAL OF ALL CUSTOMERS: PHP {grand_total_preview:,.2f}", font=("Arial", 12, "bold")).pack(anchor="e", padx=14, pady=5)
            preview_actions = ttk.Frame(preview); preview_actions.pack(fill="x", padx=12, pady=8)
            ttk.Button(preview_actions, text="EXPORT", command=lambda: export_combined_report(preview)).pack(side="left", padx=5)
            ttk.Button(preview_actions, text="PRINT", command=lambda: print_customer_report(preview)).pack(side="left", padx=5)
            ttk.Button(preview_actions, text="Close", command=preview.destroy).pack(side="right", padx=5)

        def export_combined_report(parent):
            import csv
            from tkinter import filedialog
            if not report_state["loaded"]:
                return
            path = filedialog.asksaveasfilename(parent=parent, defaultextension=".csv",
                initialfile=f"customer_sales_report_{report_state['start']}_to_{report_state['end']}.csv",
                filetypes=[("Excel-compatible CSV", "*.csv")])
            if not path:
                return
            try:
                with open(path, "w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    writer.writerow([f"CUSTOMER SALES REPORT | {report_state['start']} to {report_state['end']} | Payment: {payment_filter.get()}"])
                    writer.writerow(["Date", "Sale ID", "Customer", "Customer Code", "Part Code", "Part Name", "Qty", "Unit Price", "Purchase Total", "Payment"])
                    for detail in report_state["detail_rows"]:
                        writer.writerow(detail)
                    writer.writerow([])
                    writer.writerow(["CUSTOMER TOTALS", "Customer Code", "Transactions", "Item Units", "Cash Total", "Credit Total", "All Purchases Total"])
                    for summary in report_state["summary_rows"]:
                        writer.writerow(summary)
                    grand_total = sum(float(row[6] or 0) for row in report_state["summary_rows"])
                    writer.writerow(["GRAND TOTAL OF ALL CUSTOMERS", "", "", "", "", "", grand_total])
                messagebox.showinfo("Export Complete", f"Report saved to:\n{path}", parent=parent)
            except OSError as exc:
                messagebox.showerror("Export Error", str(exc), parent=parent)

        def export_rows(kind):
            import csv
            from tkinter import filedialog
            if not report_state["loaded"]:
                return
            is_detail = kind == "detail"
            headers = report_state["detail_headers"] if is_detail else report_state["summary_headers"]
            raw_rows = report_state["detail_rows"] if is_detail else report_state["summary_rows"]
            if is_detail:
                rows = raw_rows
            else:
                rows = [(r[0], r[1], r[2], r[3], round(float(r[4] or 0), 2), round(float(r[5] or 0), 2), round(float(r[6] or 0), 2)) for r in raw_rows]
            suffix = "item_sales" if is_detail else "customer_totals"
            path = filedialog.asksaveasfilename(parent=win, defaultextension=".csv",
                initialfile=f"customer_{suffix}_{report_state['start']}_to_{report_state['end']}.csv",
                filetypes=[("Excel-compatible CSV", "*.csv")])
            if not path:
                return
            try:
                with open(path, "w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    writer.writerow(headers)
                    writer.writerows(rows)
                messagebox.showinfo("Export Complete", f"Report saved to:\n{path}", parent=win)
            except OSError as e:
                messagebox.showerror("Export Error", str(e), parent=win)

        def print_customer_report(parent=None):
            parent = parent or win
            if not report_state["loaded"]:
                messagebox.showinfo("Customer Sales Report", "Please click Search / View Report first.", parent=parent)
                return
            import html
            import tempfile
            import webbrowser
            start, end = report_state["start"], report_state["end"]
            pay = payment_filter.get()
            details_by_customer = {}
            for detail in report_state["detail_rows"]:
                details_by_customer.setdefault((detail[2], detail[3]), []).append(detail)
            summary_by_customer = {(row[0], row[1]): row for row in report_state["summary_rows"]}
            sections = []
            for customer_key, summary in summary_by_customer.items():
                customer_name, customer_code = customer_key
                detail_rows_html = []
                for detail in details_by_customer.get(customer_key, []):
                    detail_rows_html.append("<tr>" + "".join(
                        f"<td>{html.escape(str(value if value is not None else ''))}</td>"
                        for value in (detail[0], detail[1], detail[4], detail[5], detail[6],
                                      f"PHP {float(detail[7] or 0):,.2f}", f"PHP {float(detail[8] or 0):,.2f}", detail[9])
                    ) + "</tr>")
                subtotal = f"PHP {float(summary[6] or 0):,.2f}"
                sections.append(f"""<section class='customer'>
                    <h2>CUSTOMER: {html.escape(str(customer_name))} <small>({html.escape(str(customer_code))})</small></h2>
                    <table><thead><tr><th>Date</th><th>Sale ID</th><th>Part Code</th><th>Part Name</th><th>Qty</th><th>Unit Price</th><th>Purchase Total</th><th>Payment</th></tr></thead>
                    <tbody>{''.join(detail_rows_html)}</tbody></table>
                    <p class='subtotal'>TOTAL PURCHASES - {html.escape(str(customer_name))}: {subtotal}</p>
                </section>""")
            grand_total = sum(float(row[6] or 0) for row in report_state["summary_rows"])
            total_rows = "".join("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in (
                row[0], row[1], row[2], row[3], f"PHP {float(row[4] or 0):,.2f}",
                f"PHP {float(row[5] or 0):,.2f}", f"PHP {float(row[6] or 0):,.2f}")) + "</tr>"
                for row in report_state["summary_rows"])
            title = f"Customer Sales Report ({start} to {end}) - Payment: {pay}"
            document = f"""<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>
            <style>body{{font-family:Arial,sans-serif;margin:20px;color:#111}}h1{{text-align:center;font-size:20px}}h2{{font-size:14px;margin-bottom:6px}}
            table{{border-collapse:collapse;width:100%;font-size:9pt;margin-bottom:4px}}th,td{{border:1px solid #777;padding:4px;text-align:left;word-break:break-word}}
            th{{background:#eee}}.customer{{margin:14px 0;page-break-inside:avoid}}.subtotal{{text-align:right;font-weight:bold;margin:4px 0 12px}}
            .grand{{text-align:right;font-size:14pt;font-weight:bold;margin-top:14px}}@media print{{button{{display:none}}body{{margin:10mm}}}}</style></head>
            <body><button onclick='window.print()'>Print</button><h1>{html.escape(title)}</h1>
            {''.join(sections)}<h2>Customer Totals Summary</h2><table><thead><tr><th>Customer</th><th>Code</th><th>Transactions</th><th>Units</th><th>Cash</th><th>Credit</th><th>Purchases Total</th></tr></thead><tbody>{total_rows}</tbody></table>
            <p class='grand'>GRAND TOTAL OF ALL CUSTOMERS: PHP {grand_total:,.2f}</p></body></html>"""
            fd, path = tempfile.mkstemp(prefix="AH_customer_sales_print_", suffix=".html")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(document)
            webbrowser.open(Path(path).as_uri())

        ttk.Button(actions, text="Search / View Report", command=run_report).pack(side="left", padx=4)
        ttk.Button(actions, text="Clear Search", command=lambda: (customer_entry.set(""), item_entry.delete(0, "end"), run_report())).pack(side="left", padx=4)
        export_detail_button = ttk.Button(actions, text="Export All Item Sales (CSV)", state="disabled", command=lambda: export_rows("detail"))
        export_detail_button.pack(side="left", padx=4)
        export_summary_button = ttk.Button(actions, text="Export Customer Totals (CSV)", state="disabled", command=lambda: export_rows("summary"))
        export_summary_button.pack(side="left", padx=4)
        ttk.Button(actions, text="Open Preview", command=open_report_preview).pack(side="left", padx=4)
        ttk.Button(actions, text="Close", command=win.destroy).pack(side="right", padx=4)

    def backup_database(self):
        from tkinter import filedialog

        path = filedialog.asksaveasfilename(
            defaultextension=".dump",
            initialfile=f"dis_neon_backup_{date.today().isoformat()}.dump",
            filetypes=[("PostgreSQL backup", "*.dump")]
        )
        if not path:
            return

        temporary_path = None
        try:
            database_url = load_database_url()
            parsed = urllib.parse.urlsplit(database_url)
            query = urllib.parse.parse_qs(parsed.query)

            if not parsed.hostname or not parsed.path.lstrip("/"):
                raise ValueError("The DATABASE_URL in .env is not a valid PostgreSQL connection URL.")

            child_env = os.environ.copy()
            child_env.pop("DATABASE_URL", None)
            child_env["PGHOST"] = parsed.hostname
            child_env["PGPORT"] = str(parsed.port or 5432)
            child_env["PGUSER"] = urllib.parse.unquote(parsed.username or "")
            child_env["PGDATABASE"] = urllib.parse.unquote(parsed.path.lstrip("/"))
            child_env["PGPASSWORD"] = urllib.parse.unquote(parsed.password or "")
            child_env["PGSSLMODE"] = query.get("sslmode", ["require"])[0]
            child_env["PGCONNECT_TIMEOUT"] = "15"

            target = Path(path)
            fd, temporary_path = tempfile.mkstemp(
                prefix=".dis_neon_backup_",
                suffix=".dump",
                dir=str(target.parent)
            )
            os.close(fd)

            subprocess.run(
                ["pg_dump", "--no-password", "--format=custom", "--file", temporary_path],
                env=child_env,
                check=True,
                capture_output=True,
                text=True
            )
            os.replace(temporary_path, target)
            temporary_path = None
            messagebox.showinfo("Backup Complete", f"PostgreSQL backup saved to:\n{target}")
        except FileNotFoundError:
            messagebox.showerror(
                "pg_dump Not Found",
                "The PostgreSQL command-line tool pg_dump was not found. "
                "Install the PostgreSQL command-line tools, then try again."
            )
        except subprocess.CalledProcessError as err:
            detail = (err.stderr or err.stdout or "pg_dump failed without an error message.").strip()
            messagebox.showerror("Backup Failed", detail)
        except Exception as err:
            messagebox.showerror("Backup Failed", str(err))
        finally:
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass


    def make_tree(self, parent, columns, headings):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, pady=8)

        tree = ttk.Treeview(
            frame, columns=columns, show="headings"
        )

        for col, heading in zip(columns, headings):
            tree.heading(col, text=heading)
            tree.column(col, width=110, anchor="center")

        y = ttk.Scrollbar(
            frame, orient="vertical", command=tree.yview
        )

        x = ttk.Scrollbar(
            frame, orient="horizontal", command=tree.xview
        )

        tree.configure(
            yscrollcommand=y.set,
            xscrollcommand=x.set
        )

        tree.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")

        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        return tree

    def clear_tree(self, tree):
        for item in tree.get_children():
            tree.delete(item)


if __name__ == "__main__":
    root = tk.Tk()
    try:
        icon_path = Path(__file__).resolve().parent / "assets" / "dis_cloud.ico"
        if icon_path.exists():
            root.iconbitmap(str(icon_path))
    except Exception:
        pass
    try:
        app = PartsApp(root)
    except Exception as err:
        messagebox.showerror("DIS Startup Failed", str(err), parent=root)
        root.destroy()
    else:
        root.mainloop()
