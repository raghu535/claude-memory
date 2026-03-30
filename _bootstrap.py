import base64, sys
data = open(sys.argv[1]).read()
content = base64.b64decode(data)
with open(sys.argv[2], 'wb') as out:
    out.write(content)
print('Written', sys.argv[2])
