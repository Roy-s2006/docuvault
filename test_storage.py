import os
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

url = os.environ.get("SUPABASE_URL")
key = os.environ.get("SUPABASE_SECRET_KEY")
bucket_name = os.environ.get("SUPABASE_BUCKET", "documents")

if not url or not key:
    raise SystemExit("Missing SUPABASE_URL or SUPABASE_SECRET_KEY in .env")

client = create_client(url, key)
bucket = client.storage.from_(bucket_name)

bucket.upload(
    "test/hello.txt",
    b"hello from DocuVault",
    {"content-type": "text/plain", "upsert": "true"},
)
print("1. Upload OK")

print("2. Files in test folder:", [f["name"] for f in bucket.list("test")])

bucket.remove(["test/hello.txt"])
print("3. Test file removed. Storage connection works!")