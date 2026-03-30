import pathlib, textwrap
p = pathlib.Path(r"C:\Code\claude-memory	rend_alignment.py")
p.write_text(open(r"C:\Code\claude-memory\_trend_content.txt", encoding="utf-8").read(), encoding="utf-8")
print("Written:", p)
