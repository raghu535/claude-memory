import base64,sys
with open(sys.argv[1],"wb") as f:
    import sys as s
    data=s.stdin.buffer.read()
    f.write(base64.b64decode(data))
print("OK")
