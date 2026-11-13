"""
Paradox-HyperEngine
Industrial-Grade High-Concurrency Multi-Segmented Download Engine
"""

from .aria_backend import AriaBackend
from .engine import HyperEngine
from .fallback_backend import FallbackBackend
from .utils import compute_sha256, format_bytes, format_speed, resolve_aria2c_binary

__version__ = "1.0.0"

_default_engine = None


def get_default_engine() -> HyperEngine:
    global _default_engine
    if _default_engine is None:
        _default_engine = HyperEngine()
    return _default_engine


def download(url: str, dest, **kwargs):
    """Convenience functional download using default engine singleton."""
    return get_default_engine().download(url, dest, **kwargs)


def download_batch(urls, dest_dir, **kwargs):
    """Convenience functional batch download using default engine singleton."""
    return get_default_engine().download_batch(urls, dest_dir, **kwargs)


__all__ = [
    "HyperEngine",
    "AriaBackend",
    "FallbackBackend",
    "download",
    "download_batch",
    "format_bytes",
    "format_speed",
    "compute_sha256",
    "resolve_aria2c_binary",
]
