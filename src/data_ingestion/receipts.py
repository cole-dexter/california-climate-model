"""Shared byte handling for manually collected, locally timestamped observations."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime

import httpx


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(data) -> bytes:
    return json.dumps(data, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def fetch_bytes(client: httpx.Client, source: str, params: dict, limit: int) -> bytes:
    buf = bytearray()
    with client.stream("GET", source, params=params, follow_redirects=False) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(65536):
            if len(buf) + len(chunk) > limit:
                raise ValueError("Oversized observation response")
            buf.extend(chunk)
    return bytes(buf)


@dataclass
class Edition:
    available: datetime
    payload: bytes
    expires: datetime | None = None

    @property
    def sha256(self):
        return digest(self.payload)

    @property
    def key(self):
        # Distinguish a later reappearance of the same payload. The full digest
        # remains in the manifest. The numeric key fits spreadsheet precision.
        return int(digest(self.available.isoformat().encode() + self.payload)[:12], 16)
