"""
One-time script: copy your data from the local database (SQLite)
to the online database (Supabase Postgres).

Safe by design:
  - The local database is only READ, never changed or deleted.
  - Shows what it will copy and asks you to type YES first.
  - Stops if the online database already contains data.
  - The copy happens in one go: if anything fails, nothing is saved.
"""

import os

from sqlalchemy import create_engine, select, text

from config import Config, DB_PATH
from models import db, User, Category, Document  # noqa: F401 (registers the tables)

if not os.environ.get("DATABASE_URL"):
    raise SystemExit("DATABASE_URL is missing in your .env file.")

if not DB_PATH.exists():
    raise SystemExit(f"Local database not found: {DB_PATH}")

sqlite_engine = create_engine("sqlite:///" + DB_PATH.as_posix())
pg_engine = create_engine(Config.SQLALCHEMY_DATABASE_URI, pool_pre_ping=True)

tables = db.metadata.sorted_tables  # parents first: user, category, document

# ---------- Show what will be copied (read-only) ----------

print("\nData in your LOCAL database:")

local_counts = {}

with sqlite_engine.connect() as src:
    for table in tables:
        count = src.execute(select(table)).fetchall()
        local_counts[table.name] = len(count)
        print(f"  {table.name}: {len(count)} rows")

answer = input("\nType YES to copy this data to the online database: ").strip()

if answer != "YES":
    raise SystemExit("Cancelled. Nothing was changed.")

# ---------- Prepare the online database ----------

db.metadata.create_all(pg_engine)  # creates the tables if they are missing

with pg_engine.connect() as dst:
    for table in tables:
        existing = dst.execute(select(table)).fetchall()
        if existing:
            raise SystemExit(
                f"The online table '{table.name}' already has data. "
                "Stopped to avoid duplicates. Nothing was copied."
            )

# ---------- Copy everything in ONE transaction ----------

with sqlite_engine.connect() as src, pg_engine.begin() as dst:

    for table in tables:
        rows = [dict(row._mapping) for row in src.execute(select(table))]

        if rows:
            dst.execute(table.insert(), rows)

        print(f"Copied {len(rows)} rows into {table.name}")

    # Make sure new records get fresh ids after the copied ones
    for table in tables:
        name = table.name
        dst.execute(text(
            f"SELECT setval(pg_get_serial_sequence('\"{name}\"', 'id'), "
            f"COALESCE((SELECT MAX(id) FROM \"{name}\"), 1), "
            f"(SELECT MAX(id) IS NOT NULL FROM \"{name}\"))"
        ))

# ---------- Check the result ----------

print("\nChecking the online database:")

all_match = True

with pg_engine.connect() as dst:
    for table in tables:
        online = len(dst.execute(select(table)).fetchall())
        ok = online == local_counts[table.name]
        all_match = all_match and ok
        print(f"  {table.name}: local {local_counts[table.name]} / online {online}  {'OK' if ok else 'MISMATCH'}")

if all_match:
    print("\nAll data copied correctly. Your local database was NOT changed.")
else:
    print("\nSomething does not match. Send me this screen.")
