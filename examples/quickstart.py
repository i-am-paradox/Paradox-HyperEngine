#!/usr/bin/env python3
"""
Quickstart Example for Paradox-HyperEngine
"""

import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hyper_engine import HyperEngine, format_bytes, format_speed


def main():
    print("🚀 Initializing Paradox-HyperEngine...")
    engine = HyperEngine(max_connections=16)

    print(f"[*] Native Hardware Acceleration: {engine.has_native_acceleration}")

    # Test downloading a sample public asset
    test_url = "https://speed.cloudflare.com/__down?bytes=10485760"  # 10 MB payload
    output_path = Path("./temp_download_10mb.bin")

    print("[*] Downloading 10MB test payload from Cloudflare CDN...")

    def on_progress(downloaded, total, speed):
        pct = (downloaded / total * 100) if total > 0 else 0
        sys.stdout.write(
            f"\r  ⚡ Progress: {pct:.1f}% ({format_bytes(downloaded)}/{format_bytes(total)}) @ {format_speed(speed)}   "
        )
        sys.stdout.flush()

    try:
        saved = engine.download(test_url, output_path, on_progress=on_progress)
        print(f"\n\n[✓] Successfully downloaded to: {saved} ({format_bytes(saved.stat().st_size)})")
    finally:
        if output_path.exists():
            output_path.unlink()
            print("[*] Cleaned up temporary test file.")


if __name__ == "__main__":
    main()
