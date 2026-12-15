"""
Aria2c Accelerated Multi-Segment Native Controller
"""

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from .utils import resolve_aria2c_binary


class AriaBackend:
    """Controls the native aria2c multi-connection binary."""

    def __init__(self, aria_bin: str | None = None):
        self.aria_bin = aria_bin or resolve_aria2c_binary()

    def is_available(self) -> bool:
        return self.aria_bin is not None and os.path.exists(self.aria_bin)

    def download(
        self,
        url: str,
        dest_path: Path,
        connections: int = 16,
        split: int = 16,
        min_split_size: str = "1M",
        on_progress: Callable[[int, int, float], None] | None = None,
        headers: dict | None = None,
        timeout_sec: int = 600,
        verify_ssl: bool = True,
    ) -> bool:
        """
        Executes aria2c download with maximum hardware acceleration.
        """
        if not self.is_available():
            raise RuntimeError("aria2c binary not available on this host.")

        dest_path = Path(dest_path).resolve()
        dest_dir = dest_path.parent
        dest_dir.mkdir(parents=True, exist_ok=True)
        filename = dest_path.name
        clamped_conns = max(1, min(int(connections), 16))
        clamped_split = max(1, min(int(split), 16))

        cmd = [
            self.aria_bin,
            f"--dir={dest_dir}",
            f"--out={filename}",
            f"-x{clamped_conns}",
            f"-s{clamped_split}",
            f"-k{min_split_size}",
            "--file-allocation=none",
            "--disk-cache=64M",
            "--enable-mmap=true",
            "--auto-file-renaming=false",
            "--allow-overwrite=true",
            "--max-connection-per-server=16",
            "--summary-interval=1",
            "--show-console-readout=false",
            "--stderr=true",
            f"--check-certificate={'true' if verify_ssl else 'false'}",
            "--connect-timeout=15",
            "--timeout=30",
            "--max-tries=5",
            "--retry-wait=2",
        ]

        if headers:
            for k, v in headers.items():
                if "\r" in str(k) or "\n" in str(k) or "\r" in str(v) or "\n" in str(v):
                    raise ValueError(f"Invalid header contains newline characters: {k!r}")
                cmd.append(f"--header={k}: {v}")

        cmd.append(url)

        start_time = time.time()
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        try:
            _, stderr = proc.communicate(timeout=timeout_sec)
            code = proc.returncode
            if code == 0 and dest_path.exists() and dest_path.stat().st_size > 0:
                if on_progress:
                    size = dest_path.stat().st_size
                    duration = max(0.001, time.time() - start_time)
                    on_progress(size, size, size / duration)
                return True
            return False
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return False
        except Exception:
            if proc.poll() is None:
                proc.kill()
            return False
