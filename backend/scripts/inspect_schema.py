import sqlite3, json, os, sys

db_path = os.path.join('backend','healthcare_records.db')
if not os.path.exists(db_path):
    print('DB not found', db_path)
    sys.exit(1)
conn = sqlite3.connect(db_path)
cur = conn.cursor()

def dump_table(name):
    cur.execute(f"PRAGMA table_info({name})")
    cols = cur.fetchall()
    print(f'--- {name} columns ---')
    print(json.dumps(cols, indent=2))

for table in ['doctor_profiles','doctor_verification_applications','users']:
    dump_table(table)

conn.close()
