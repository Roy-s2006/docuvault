import os

from sqlalchemy import create_engine, inspect, text

from config import Config

if not os.environ.get("DATABASE_URL"):
    raise SystemExit("DATABASE_URL is missing in your .env file")

engine = create_engine(Config.SQLALCHEMY_DATABASE_URI, pool_pre_ping=True)

with engine.connect() as conn:
    print("1. Connected to:", engine.dialect.name)
    print("2. Server:", conn.execute(text("SELECT version()")).scalar()[:30])
    print("3. Tables already there:", inspect(engine).get_table_names())

print("Connection works! Nothing was changed.")