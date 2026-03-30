import sqlite3, sys, io, statistics
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

db = sqlite3.connect(r"C:\Code1\options-pro-with-patterns-diagnosticsackend\options_pro.db")
db.row_factory = sqlite3.Row