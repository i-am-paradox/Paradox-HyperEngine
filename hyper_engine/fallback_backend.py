"""
Pure-Python Parallel Segmented Fallback Engine
Multi-threaded HTTP Range request chunk worker with atomic assembly.
"""

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

from .utils import probe_http_resource


class FallbackBackend:
    """Pure-Python multi-connection downloader using HTTP Range requests."""

    def __init__(self, default_threads: int = 8, chunk_buffer_size: int = 64 * 1024):
        self.default_threads = default_threads
        self.chunk_buffer_size = chunk_buffer_size

    def download(
        self,
        url: str,
        dest_path: Path,
        connections: int = 8,
        on_progress: Callable[[int, int, float], None] | None = None,
        headers: dict | None = None,
        timeout_sec: int = 600,
    ) -> bool:
        dest_path = Path(dest_path).resolve()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest_path.with_suffix(dest_path.suffix + ".hyperpart")

        # Probe resource capabilities
        content_length, supports_ranges, final_url = probe_http_resource(
            url, custom_headers=headers
        )

        if not supports_ranges or content_length <= 1024 * 1024 or connections <= 1:
            # Single-stream fallback
            return self._download_single_stream(
                final_url, dest_path, part_path, headers, on_progress, timeout_sec
            )

        return self._download_segmented(
            final_url,
            dest_path,
            part_path,
            content_length,
            connections,
            headers,
            on_progress,
            timeout_sec,
        )

    def _download_single_stream(
        self,
        url: str,
        dest_path: Path,
        part_path: Path,
        headers: dict | None,
        on_progress: Callable[[int, int, float], None] | None,
        timeout_sec: int,
    ) -> bool:
        req_headers = {"User-Agent": "Mozilla/5.0 (compatible; Paradox-HyperEngine/1.0)"}
        if headers:
            req_headers.update(headers)

        start_time = time.time()
        downloaded = 0
        try:
            with requests.get(url, headers=req_headers, stream=True, timeout=timeout_sec) as r:
                r.raise_for_status()
                total = int(r.headers.get("Content-Length", 0))
                with open(part_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=self.chunk_buffer_size):
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if on_progress:
                            elapsed = max(0.001, time.time() - start_time)
                            on_progress(downloaded, total, downloaded / elapsed)

            if part_path.exists() and part_path.stat().st_size > 0:
                part_path.replace(dest_path)
                return True
            return False
        except Exception:
            if part_path.exists():
                try:
                    part_path.unlink()
                except Exception:
                    pass
            return False

    def _download_segmented(
        self,
        url: str,
        dest_path: Path,
        part_path: Path,
        total_size: int,
        num_chunks: int,
        headers: dict | None,
        on_progress: Callable[[int, int, float], None] | None,
        timeout_sec: int,
    ) -> bool:
        num_chunks = max(2, min(num_chunks, 16))
        chunk_size = total_size // num_chunks
        ranges: list[tuple[int, int, int]] = []

        for i in range(num_chunks):
            start = i * chunk_size
            end = (start + chunk_size - 1) if i < num_chunks - 1 else (total_size - 1)
            ranges.append((i, start, end))

        # Pre-allocate sparse output file
        with open(part_path, "wb") as f:
            f.seek(total_size - 1)
            f.write(b"\0")

        file_lock = threading.Lock()
        progress_lock = threading.Lock()
        downloaded_bytes = 0
        start_time = time.time()
        failed = False

        def _fetch_range(chunk_idx: int, start: int, end: int) -> bool:
            nonlocal downloaded_bytes, failed
            if failed:
                return False

            req_headers = {
                "User-Agent": "Mozilla/5.0 (compatible; Paradox-HyperEngine/1.0)",
                "Range": f"bytes={start}-{end}",
            }
            if headers:
                req_headers.update(headers)

            for attempt in range(4):
                if failed:
                    return False
                try:
                    with requests.get(
                        url, headers=req_headers, stream=True, timeout=timeout_sec
                    ) as r:
                        if r.status_code not in (200, 206):
                            time.sleep(1)
                            continue

                        current_offset = start
                        for chunk in r.iter_content(chunk_size=self.chunk_buffer_size):
                            if failed or not chunk:
                                break
                            chunk_len = len(chunk)
                            with file_lock:
                                with open(part_path, "r+b") as out_f:
                                    out_f.seek(current_offset)
                                    out_f.write(chunk)
                            current_offset += chunk_len
                            with progress_lock:
                                downloaded_bytes += chunk_len
                                if on_progress:
                                    elapsed = max(0.001, time.time() - start_time)
                                    on_progress(
                                        downloaded_bytes, total_size, downloaded_bytes / elapsed
                                    )
                        return True
                except Exception:
                    time.sleep(1.5 * (attempt + 1))
            failed = True
            return False

        with ThreadPoolExecutor(max_workers=num_chunks) as executor:
            futures = [executor.submit(_fetch_range, idx, s, e) for idx, s, e in ranges]
            results = [f.result() for f in as_completed(futures)]

        if (
            all(results)
            and not failed
            and part_path.exists()
            and part_path.stat().st_size == total_size
        ):
            part_path.replace(dest_path)
            return True
        else:
            if part_path.exists():
                try:
                    part_path.unlink()
                except Exception:
                    pass
            return False
