"""
Core HyperEngine Unified API Interface
"""

import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import unquote, urlparse

from .aria_backend import AriaBackend
from .fallback_backend import FallbackBackend
from .utils import compute_sha256


def _filename_from_url(url: str) -> str:
    """Extracts a sanitized single-segment filename from a URL."""
    parsed = urlparse(url)
    raw_name = unquote(parsed.path.rstrip("/").split("/")[-1]) if parsed.path else ""
    safe_name = Path(raw_name).name if raw_name else ""
    if not safe_name or safe_name in (".", ".."):
        return "download.file"
    return safe_name


def _unique_dest_path(out_dir: Path, filename: str, used_names: set[str]) -> Path:
    """Returns a non-colliding Path inside out_dir for batch downloads."""
    candidate = filename
    if candidate in used_names:
        stem = Path(filename).stem
        suffix = Path(filename).suffix
        idx = 2
        while f"{stem}_{idx}{suffix}" in used_names:
            idx += 1
        candidate = f"{stem}_{idx}{suffix}"
    used_names.add(candidate)
    return out_dir / candidate


class HyperEngine:
    """
    Industrial-Grade Hybrid Download Engine.
    Combines aria2c native performance with pure-Python resilient fallback.
    """

    def __init__(
        self,
        prefer_native: bool = True,
        max_connections: int = 16,
        aria_bin: str | None = None,
        verify_ssl: bool = True,
    ):
        if max_connections < 1:
            raise ValueError("max_connections must be >= 1")
        self.prefer_native = prefer_native
        self.max_connections = max_connections
        self.verify_ssl = verify_ssl
        self.aria = AriaBackend(aria_bin=aria_bin)
        self.fallback = FallbackBackend()
        self._state_lock = threading.Lock()
        self.last_used_backend: str | None = None

    @property
    def has_native_acceleration(self) -> bool:
        """Returns True if native aria2c acceleration is available."""
        return self.aria.is_available()

    def download(
        self,
        url: str,
        dest: str | Path,
        sha256: str | None = None,
        connections: int | None = None,
        headers: dict[str, str] | None = None,
        on_progress: Callable[[int, int, float], None] | None = None,
        timeout_sec: int = 600,
        verify_ssl: bool | None = None,
    ) -> Path:
        """
        Downloads a single URL with maximum acceleration.
        Returns the resolved Path of the downloaded file.
        Raises RuntimeError on failure.
        """
        raw_dest = str(dest)
        is_dir_target = raw_dest.endswith(("/", os.sep)) or Path(dest).is_dir()
        dest_path = Path(dest).resolve()
        if is_dir_target:
            dest_path = dest_path / _filename_from_url(url)

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        active_conns = self.max_connections if connections is None else connections
        if active_conns < 1:
            raise ValueError("connections must be >= 1")
        use_ssl = self.verify_ssl if verify_ssl is None else verify_ssl

        success = False
        used_backend = "none"

        # 1. Attempt Native Hardware-Accelerated Engine
        if self.prefer_native and self.aria.is_available():
            try:
                success = self.aria.download(
                    url=url,
                    dest_path=dest_path,
                    connections=active_conns,
                    on_progress=on_progress,
                    headers=headers,
                    timeout_sec=timeout_sec,
                    verify_ssl=use_ssl,
                )
                if success:
                    used_backend = "aria2c_native"
            except Exception:
                success = False

        # 2. Resilient Pure-Python Fallback
        if not success:
            success = self.fallback.download(
                url=url,
                dest_path=dest_path,
                connections=min(active_conns, 8),
                on_progress=on_progress,
                headers=headers,
                timeout_sec=timeout_sec,
                verify_ssl=use_ssl,
            )
            if success:
                used_backend = "python_segmented_fallback"

        if not success or not dest_path.exists():
            raise RuntimeError(f"Download failed for URL: {url}")

        # Checksum Verification
        if sha256:
            computed = compute_sha256(dest_path)
            if computed.lower() != sha256.lower():
                dest_path.unlink()
                raise ValueError(
                    f"Checksum mismatch for {dest_path.name}! Expected: {sha256}, Got: {computed}"
                )

        with self._state_lock:
            self.last_used_backend = used_backend
        return dest_path

    def download_batch(
        self,
        urls: list[str],
        dest_dir: str | Path,
        max_concurrency: int = 4,
        on_item_complete: Callable[[str, Path | None, bool], None] | None = None,
        connections: int | None = None,
        verify_ssl: bool | None = None,
    ) -> dict[str, Path | None]:
        """
        Downloads a batch of URLs concurrently with bounded queue management.
        """
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be >= 1")
        out_dir = Path(dest_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        results: dict[str, Path | None] = {}

        used_names: set[str] = set()
        targets = [
            (url, _unique_dest_path(out_dir, _filename_from_url(url), used_names)) for url in urls
        ]

        def _worker(u: str, target_path: Path):
            try:
                path = self.download(u, target_path, connections=connections, verify_ssl=verify_ssl)
                if on_item_complete:
                    on_item_complete(u, path, True)
                return u, path
            except Exception:
                if on_item_complete:
                    on_item_complete(u, None, False)
                return u, None

        with ThreadPoolExecutor(max_workers=max_concurrency) as executor:
            futures = [executor.submit(_worker, url, target_path) for url, target_path in targets]
            for f in as_completed(futures):
                u, p = f.result()
                results[u] = p

        return results
