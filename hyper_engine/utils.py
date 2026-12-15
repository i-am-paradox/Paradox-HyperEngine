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


def _parse_non_negative_int(value: str | None) -> int:
    """Parses a non-negative integer header value, returning 0 on missing/invalid values."""
    if not value:
        return 0
    stripped = value.strip()
    return int(stripped) if stripped.isdigit() else 0


def probe_http_resource(
    url: str,
    timeout: float = 10.0,
    custom_headers: dict | None = None,
    verify_ssl: bool = True,
) -> tuple[int, bool, str]:
    """
    Probes remote URL using HTTP HEAD (with Range GET fallback).
    Returns: (content_length, supports_ranges, final_url)
    """
    headers = {"User-Agent": "Mozilla/5.0 (compatible; Paradox-HyperEngine/1.0)"}
    if custom_headers:
        headers.update(custom_headers)

    try:
        with requests.head(
            url, headers=headers, allow_redirects=True, timeout=timeout, verify=verify_ssl
        ) as head_resp:
            status_code = head_resp.status_code
            resp_headers = head_resp.headers
            final_url = head_resp.url
            used_range_get = False

            if status_code >= 400:
                # Fallback to 1-byte Range GET if HEAD is forbidden/ignored by server
                get_headers = {**headers, "Range": "bytes=0-0"}
                with requests.get(
                    url,
                    headers=get_headers,
                    stream=True,
                    allow_redirects=True,
                    timeout=timeout,
                    verify=verify_ssl,
                ) as get_resp:
                    status_code = get_resp.status_code
                    resp_headers = get_resp.headers
                    final_url = get_resp.url
                    used_range_get = True

        if status_code >= 400:
            return 0, False, final_url

        content_length = _parse_non_negative_int(resp_headers.get("Content-Length"))
        unknown_total = False

        # If Content-Range is present, extract total size (e.g. "bytes 0-0/12345" or "bytes 0-0/*")
        if "Content-Range" in resp_headers:
            cr = resp_headers["Content-Range"]
            if "/" in cr:
                total_part = cr.split("/")[-1].strip()
                if total_part == "*":
                    content_length = 0
                    unknown_total = True
                elif total_part.isdigit():
                    content_length = int(total_part)

        if used_range_get:
            # Only trust range support if the server actually honored Range with 206 + known total
            accept_ranges = (
                status_code == 206 and "Content-Range" in resp_headers and not unknown_total
            )
        else:
            accept_ranges = resp_headers.get("Accept-Ranges", "").lower() == "bytes" or (
                "Content-Range" in resp_headers and not unknown_total
            )
        return content_length, accept_ranges, final_url
    except Exception:
        return 0, False, url


def compute_sha256(filepath: Path, chunk_size: int = 1024 * 1024) -> str:
    """Computes SHA-256 hash of a local file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()
