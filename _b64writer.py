import sys, base64, pathlib
b = sys.stdin.read().strip()
pathlib.Path(sys.argv[1]).write_bytes(base64.b64decode(b))
print("OK")
