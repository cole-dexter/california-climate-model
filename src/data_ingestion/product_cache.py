"""Optional shared disk cache for validated public weather products and terrain tiles.

Keys are hashed. Values may contain locations. Store the SQLite file in a private
directory outside the checkout. Lock contention or corruption is a cache miss.
"""
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from time import time

_MAX_BYTES = 4 * 1024**2
_MAX_ITEMS = 128


def _connect():
    folder = Path(os.environ["CLIMATE_CACHE_DIR"]).expanduser()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "observatory-products-v1.sqlite3"
    path.touch(mode=0o600, exist_ok=True)
    db = sqlite3.connect(path, timeout=0.1)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS product "
                   "(key TEXT PRIMARY KEY, expires REAL, saved REAL, digest BLOB, payload BLOB)")
    except sqlite3.Error:
        db.close()
        raise
    return db


def _digest(key):
    return hashlib.sha256(json.dumps(key, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read(key):
    if not os.environ.get("CLIMATE_CACHE_DIR"):
        return None
    try:
        now = time()
        with closing(_connect()) as db:
            row = db.execute(
                "SELECT digest,payload FROM product WHERE key=? AND saved<=? AND expires>? AND length(payload)<=?",
                (_digest(key), now, now, _MAX_BYTES),
            ).fetchone()
        if row and isinstance(row[1], bytes) and hashlib.sha256(row[1]).digest() == row[0]:
            return row[1]
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        pass
    return None


def write(key, payload: bytes, ttl: float) -> None:
    if not os.environ.get("CLIMATE_CACHE_DIR") or not payload or len(payload) > _MAX_BYTES:
        return
    try:
        now = time()
        with closing(_connect()) as db, db:
            db.execute("DELETE FROM product WHERE expires<=?", (now,))
            db.execute("INSERT OR REPLACE INTO product VALUES(?,?,?,?,?)",
                       (_digest(key), now + ttl, now, hashlib.sha256(payload).digest(), payload))
            db.execute("DELETE FROM product WHERE key IN (SELECT key FROM product ORDER BY saved DESC LIMIT -1 OFFSET ?)",
                       (_MAX_ITEMS,))
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        pass
