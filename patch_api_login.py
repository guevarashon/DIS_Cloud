# DIS API login patch
from pathlib import Path
import shutil

app = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
source = app.read_text(encoding="utf-8")

start = source.index("        def do_login():")
end = source.index("        login_button = tk.Button", start)

replacement = """        def do_login():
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
            self.dashboard()


"""

backup = app.with_name("DIS_Neon.py.before_api_login_patch")
shutil.copy2(app, backup)

app.write_text(
    source[:start] + replacement + source[end:],
    encoding="utf-8"
)

print("Patch applied.")
print("Backup:", backup)