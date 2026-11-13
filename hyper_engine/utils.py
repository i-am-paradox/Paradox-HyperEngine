"""
Paradox-HyperEngine Utility Helpers
"""

import hashlib
import os
import shutil
from pathlib import Path

import requests


def format_bytes(size_bytes: float) -> str:
    """Formats bytes into human-readable representation."""
    if size_bytes <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    unit_idx = 0
    val = float(size_bytes)
    while val >= 1024.0 and unit_idx < len(units) - 1:
        val /= 1024.0
        unit_idx += 1
    return f"{val:.2f} {units[unit_idx]}"


def format_speed(bytes_per_sec: float) -> str:
    """Formats transfer speed into human-readable string."""
    return f"{format_bytes(bytes_per_sec)}/s"


def resolve_aria2c_binary() -> str | None:
    """Finds aria2c binary in system PATH or common paths."""
    found = shutil.which("aria2c")
    if found:
        return found
    candidates = [
        "/usr/local/bin/aria2c",
        "/opt/homebrew/bin/aria2c",
        "/usr/bin/aria2c",
        "/bin/aria2c",
        os.path.expanduser("~/.local/bin/aria2c"),
    ]
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def probe_http_resource(
    url: str, timeout: float = 10.0, custom_headers: dict | None = None
) -> tuple[int, bool, str]:
    """
    Probes remote URL using HTTP HEAD.
    Returns: (content_length, supports_ranges, final_url)
    """
    headers = {"User-Agent": "Mozilla/5.0 (compatible; Paradox-HyperEngine/1.0)"}
    if custom_headers:
        headers.update(custom_headers)

    try:
        r = requests.head(url, headers=headers, allow_redirects=True, timeout=timeout)
        if r.status_code >= 400:
            # Fallback to range GET if HEAD is forbidden/ignored by server
            headers["Range"] = "bytes=0-0"
            r = requests.get(
                url, headers=headers, stream=True, allow_redirects=True, timeout=timeout
            )

        content_length = int(r.headers.get("Content-Length", 0))
        # If Content-Range is present, extract total size
        if "Content-Range" in r.headers:
            cr = r.headers["Content-Range"]
            if "/" in cr:
                total_part = cr.split("/")[-1].strip()
                if total_part.isdigit():
                    content_length = int(total_part)

        accept_ranges = (
            r.headers.get("Accept-Ranges", "").lower() == "bytes" or "Content-Range" in r.headers
        )
        return content_length, accept_ranges, r.url
    except Exception:
        return 0, False, url


def compute_sha256(filepath: Path, chunk_size: int = 1024 * 1024) -> str:
    """Computes SHA-256 hash of a local file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()
