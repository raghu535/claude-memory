import sys, base64
data = open(sys.argv[1], "r").read()
decoded = base64.b64decode(data)
with open(sys.argv[2], "wb") as out:
    out.write(decoded)
print("Written", len(decoded), "bytes to", sys.argv[2])
