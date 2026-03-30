import base64, sys
data = sys.stdin.buffer.read()
decoded = base64.b64decode(data)
with open("C:/Code/claude-memory/raw_vs_actual.py", "wb") as f:
    f.write(decoded)
print(f"Written {len(decoded)} bytes")
