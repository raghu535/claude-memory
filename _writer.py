import sys, pathlib
target = pathlib.Path(sys.argv[1])
target.write_text(sys.stdin.read(), encoding="utf-8")
print(f"Wrote {target}")
