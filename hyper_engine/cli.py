"""
Paradox-HyperEngine Interactive CLI Entrypoint
"""

import argparse
import sys
import time
from pathlib import Path

from .engine import HyperEngine
from .utils import format_bytes, format_speed, resolve_aria2c_binary

BANNER = r"""
  ____                           _
 |  _ \ __ _ _ __ __ _  __| | _____  __
 | |_) / _` | '__/ _` |/ _` |/ _ \ \/ /
 |  __/ (_| | | | (_| | (_| | (_) >  <
 |_|   \__,_|_|  \__,_|\__,_|\___/_/\_\
  _   _                       _____
 | | | |_   _ _ __   ___ _ __| ____|_ __   __ _
 | |_| | | | | '_ \ / _ \ '__|  _| | '_ \ / _` |
 |  _  | |_| | |_) |  __/ |  | |___| | | | (_| |
 |_| |_|\__, | .__/ \___|_|  |_____|_| |_|\__, |
        |___/|_|                          |___/
       [ Accelerated Multi-Segment Delivery ]
"""


def print_progress_bar(current: int, total: int, speed_bps: float, length: int = 35):
    if total <= 0:
        bar = "░" * length
        percent_str = "??%"
    else:
        fraction = min(1.0, current / total)
        filled = int(length * fraction)
        bar = "█" * filled + "░" * (length - filled)
        percent_str = f"{fraction * 100:.1f}%"

    cur_fmt = format_bytes(current)
    tot_fmt = format_bytes(total) if total > 0 else "Unknown"
    spd_fmt = format_speed(speed_bps)

    line = f"\r⚡ [{bar}] {percent_str} | {cur_fmt}/{tot_fmt} @ {spd_fmt} "
    sys.stdout.write(line)
    sys.stdout.flush()


def cmd_download(args):
    if args.connections < 1:
        print("\033[1;31m[-] --connections must be >= 1\033[0m")
        sys.exit(2)

    print(BANNER)
    verify_ssl = not getattr(args, "insecure", False)
    engine = HyperEngine(max_connections=args.connections, verify_ssl=verify_ssl)
    backend_name = (
        "Hardware-Accelerated aria2c"
        if engine.has_native_acceleration
        else "Pure-Python Segmented Engine"
    )
    print(f"[*] Engine Active: \033[1;32m{backend_name}\033[0m")
    print(f"[*] Target URL:    {args.url}")

    dest = Path(args.output) if args.output else Path.cwd()
    print(f"[*] Destination:   {dest}")

    start_time = time.time()
    try:

        def _cb(cur, tot, spd):
            print_progress_bar(cur, tot, spd)

        saved = engine.download(
            args.url,
            dest=args.output or Path.cwd(),
            sha256=args.sha256,
            connections=args.connections,
            on_progress=_cb,
        )
        print("\n\n\033[1;32m[✓] Download Completed Successfully!\033[0m")
        print(f"📁 Output File: {saved} ({format_bytes(saved.stat().st_size)})")
        print(f"⏱️ Total Time:  {time.time() - start_time:.2f}s")
    except Exception as e:
        print(f"\n\n\033[1;31m[✗] Download Failed: {e}\033[0m")
        sys.exit(1)


def cmd_batch(args):
    if args.concurrency < 1 or getattr(args, "connections", 16) < 1:
        print("\033[1;31m[-] --concurrency and --connections must be >= 1\033[0m")
        sys.exit(2)

    print(BANNER)
    urls_file = Path(args.file)
    if not urls_file.exists():
        print(f"\033[1;31m[-] URLs file not found: {urls_file}\033[0m")
        sys.exit(1)

    urls = [
        line.strip()
        for line in urls_file.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    print(f"[*] Loaded {len(urls)} URLs from {urls_file.name}")
    out_dir = Path(args.dir)
    print(f"[*] Target Directory: {out_dir}")

    verify_ssl = not getattr(args, "insecure", False)
    connections = getattr(args, "connections", 16)
    engine = HyperEngine(max_connections=connections, verify_ssl=verify_ssl)

    def _item_done(u, p, ok):
        status = "\033[1;32mSUCCESS\033[0m" if ok else "\033[1;31mFAILED\033[0m"
        fname = p.name if p else "None"
        print(f" [{status}] {fname} ⬅️ {u[:60]}")

    results = engine.download_batch(
        urls,
        dest_dir=out_dir,
        max_concurrency=args.concurrency,
        on_item_complete=_item_done,
        connections=connections,
        verify_ssl=verify_ssl,
    )
    succeeded = sum(1 for p in results.values() if p is not None)
    print(f"\n[✓] Batch Completed: {succeeded}/{len(results)} files downloaded.")
    if succeeded < len(results):
        sys.exit(1)


def cmd_doctor(args):
    print(BANNER)
    print("🔬 Running Paradox-HyperEngine Environment Diagnostics...\n")
    aria_bin = resolve_aria2c_binary()
    if aria_bin:
        print(f"  [✓] Native aria2c Binary:       FOUND ({aria_bin})")
    else:
        print(
            "  [!] Native aria2c Binary:       NOT FOUND (Using pure-Python multithread fallback)"
        )

    import requests

    try:
        r = requests.get("https://1.1.1.1", timeout=3)
        print(f"  [✓] Internet Connectivity:      ONLINE (HTTP {r.status_code})")
    except Exception:
        print("  [✗] Internet Connectivity:      OFFLINE")

    print(f"  [✓] Python Runtime:             {sys.version.split()[0]}")
    print("\nSystem is ready to unleash maximum download throughput! 🚀\n")


def main():
    parser = argparse.ArgumentParser(description="Paradox-HyperEngine High-Speed Downloader")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Download
    p_dl = subparsers.add_parser("download", help="Download a single file")
    p_dl.add_argument("url", help="Target URL to download")
    p_dl.add_argument("-o", "--output", help="Output file path or directory")
    p_dl.add_argument(
        "-c", "--connections", type=int, default=16, help="Parallel connection chunks (default: 16)"
    )
    p_dl.add_argument("--sha256", help="Optional SHA-256 hash to verify against")
    p_dl.add_argument(
        "--insecure", action="store_true", help="Disable TLS certificate verification"
    )
    p_dl.set_defaults(func=cmd_download)

    # Batch
    p_batch = subparsers.add_parser("batch", help="Download a list of URLs from file")
    p_batch.add_argument("file", help="File containing URLs (one per line)")
    p_batch.add_argument("-d", "--dir", default="./downloads", help="Output directory")
    p_batch.add_argument("-j", "--concurrency", type=int, default=4, help="Concurrent downloads")
    p_batch.add_argument(
        "-c", "--connections", type=int, default=16, help="Parallel connection chunks (default: 16)"
    )
    p_batch.add_argument(
        "--insecure", action="store_true", help="Disable TLS certificate verification"
    )
    p_batch.set_defaults(func=cmd_batch)

    # Doctor
    p_doc = subparsers.add_parser("doctor", help="Run system diagnostics")
    p_doc.set_defaults(func=cmd_doctor)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
