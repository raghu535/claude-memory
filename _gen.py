
import os
target = os.path.join("C:", os.sep, "Code", "claude-memory", "trace_pipeline.py")
db_path = os.path.join("C:", os.sep, "Code1", "options-pro-with-patterns-diagnostics", "backend", "options_pro.db")

with open(target, "w", encoding="utf-8") as out:
    out.write(f'''import sqlite3, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

db = sqlite3.connect(r'{db_path}')
db.row_factory = sqlite3.Row
''')
print("Generator written")
