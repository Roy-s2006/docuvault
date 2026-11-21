import os

from supabase import create_client

# Documents saved in the cloud have file_path starting with this text.
# Older documents (saved in the local uploads folder) keep their old path.
CLOUD_PREFIX = "cloud:"

_client = None


def _bucket():
    """Connect to Supabase once and return the documents bucket."""
    global _client

    if _client is None:
        _client = create_client(
            os.environ["SUPABASE_URL"],
            os.environ["SUPABASE_SECRET_KEY"],
        )

    return _client.storage.from_(os.environ.get("SUPABASE_BUCKET", "documents"))


def is_cloud(document):
    return (document.file_path or "").startswith(CLOUD_PREFIX)


def cloud_key(document):
    return document.file_path[len(CLOUD_PREFIX):]


def upload_bytes(key, data, content_type):
    _bucket().upload(
        key,
        data,
        {"content-type": content_type, "upsert": "false"},
    )


def download_bytes(key):
    return _bucket().download(key)


def delete_key(key):
    _bucket().remove([key])
