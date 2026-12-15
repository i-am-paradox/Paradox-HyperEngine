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
        verify_ssl: bool = True,
    ) -> bool:
        dest_path = Path(dest_path).resolve()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest_path.with_suffix(dest_path.suffix + ".hyperpart")

        # Probe resource capabilities
        content_length, supports_ranges, final_url = probe_http_resource(
            url, custom_headers=headers, verify_ssl=verify_ssl
        )

        if not supports_ranges or content_length <= 1024 * 1024 or connections <= 1:
            # Single-stream fallback
            return self._download_single_stream(
                final_url, dest_path, part_path, headers, on_progress, timeout_sec, verify_ssl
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
            verify_ssl,
        )

    def _download_single_stream(
        self,
        url: str,
        dest_path: Path,
        part_path: Path,
        headers: dict | None,
        on_progress: Callable[[int, int, float], None] | None,
        timeout_sec: int,
        verify_ssl: bool = True,
    ) -> bool:
        req_headers = {"User-Agent": "Mozilla/5.0 (compatible; Paradox-HyperEngine/1.0)"}
        if headers:
            req_headers.update(headers)

        start_time = time.time()
        downloaded = 0
        try:
            with requests.get(
                url, headers=req_headers, stream=True, timeout=timeout_sec, verify=verify_ssl
            ) as r:
                r.raise_for_status()
                raw_cl = r.headers.get("Content-Length", "")
                total = int(raw_cl) if raw_cl.strip().isdigit() else 0
                with open(part_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=self.chunk_buffer_size):
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if on_progress:
                            elapsed = max(0.001, time.time() - start_time)
                            on_progress(downloaded, total, downloaded / elapsed)

            is_explicit_empty = raw_cl.strip() == "0" and downloaded == 0
            if part_path.exists() and (part_path.stat().st_size > 0 or is_explicit_empty):
                part_path.replace(dest_path)
                return True
            if part_path.exists():
                part_path.unlink()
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
        verify_ssl: bool = True,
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
        chunk_progress = [0] * num_chunks
        start_time = time.time()
        failed = False
        fallback_to_single = False

        with open(part_path, "r+b") as out_f:

            def _fetch_range(chunk_idx: int, start: int, end: int) -> bool:
                nonlocal failed, fallback_to_single
                if failed:
                    return False

                expected_len = end - start + 1
                req_headers = {
                    "User-Agent": "Mozilla/5.0 (compatible; Paradox-HyperEngine/1.0)",
                    "Range": f"bytes={start}-{end}",
                }
                if headers:
                    req_headers.update(headers)

                for attempt in range(4):
                    if failed:
                        return False
                    attempt_written = 0
                    try:
                        with requests.get(
                            url,
                            headers=req_headers,
                            stream=True,
                            timeout=timeout_sec,
                            verify=verify_ssl,
                        ) as r:
                            if r.status_code == 200:
                                # Server ignored Range header; abort segmented mode and fall back cleanly
                                fallback_to_single = True
                                failed = True
                                return False
                            if r.status_code != 206:
                                time.sleep(1)
                                continue

                            cr = r.headers.get("Content-Range", "")
                            if cr and not cr.startswith(f"bytes {start}-"):
                                time.sleep(1)
                                continue

                            current_offset = start
                            for chunk in r.iter_content(chunk_size=self.chunk_buffer_size):
                                if failed:
                                    return False
                                if not chunk:
                                    continue
                                remaining = expected_len - attempt_written
                                if remaining <= 0:
                                    break
                                if len(chunk) > remaining:
                                    chunk = chunk[:remaining]
                                chunk_len = len(chunk)
                                with file_lock:
                                    out_f.seek(current_offset)
                                    out_f.write(chunk)
                                current_offset += chunk_len
                                attempt_written += chunk_len
                                with progress_lock:
                                    chunk_progress[chunk_idx] = attempt_written
                                    if on_progress:
                                        total_dl = sum(chunk_progress)
                                        elapsed = max(0.001, time.time() - start_time)
                                        on_progress(total_dl, total_size, total_dl / elapsed)

                            if attempt_written == expected_len:
                                return True
                            # Truncated 206 response — reset chunk progress before retry
                            with progress_lock:
                                chunk_progress[chunk_idx] = 0
                    except Exception:
                        with progress_lock:
                            chunk_progress[chunk_idx] = 0
                    time.sleep(1.5 * (attempt + 1))
                failed = True
                return False

            with ThreadPoolExecutor(max_workers=num_chunks) as executor:
                futures = [executor.submit(_fetch_range, idx, s, e) for idx, s, e in ranges]
                results = [f.result() for f in as_completed(futures)]

        if (
            all(results)
            and not failed
            and sum(chunk_progress) == total_size
            and part_path.exists()
            and part_path.stat().st_size == total_size
        ):
            part_path.replace(dest_path)
            return True

        if part_path.exists():
            try:
                part_path.unlink()
            except Exception:
                pass

        if fallback_to_single:
            return self._download_single_stream(
                url, dest_path, part_path, headers, on_progress, timeout_sec, verify_ssl
            )
        return False
