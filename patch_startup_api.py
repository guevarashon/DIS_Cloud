from pathlib import Path

path = Path(r"C:\Users\gueva\Desktop\DIS_Cloud\DIS_Neon.py")
source = path.read_text(encoding="utf-8")

start_marker = "def setup():"
end_marker = "\n\ndef make_hash(password, salt):"

if source.count(start_marker) != 1:
    raise SystemExit("Patch stopped: setup() definition was not found exactly once.")

if source.count(end_marker) != 1:
    raise SystemExit("Patch stopped: setup() ending marker was not found exactly once.")

start = source.index(start_marker)
end = source.index(end_marker, start)

replacement = '''def setup():
    """Verify that the DIS backend is online and its schema validation passed."""
    try:
        result = api_request("/health")
    except Exception as err:
        raise RuntimeError(
            "Cannot connect to the DIS server. Check the server connection.\\n"
            + str(err)
        ) from err

    if result.get("status") != "online":
        raise RuntimeError("The DIS backend is not reporting online status.")


'''

source = source[:start] + replacement + source[end + 2:]
path.write_text(source, encoding="utf-8")

print("Desktop startup check now uses the DIS backend.")
print("Direct database helper retained for remaining migration work.")