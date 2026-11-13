"""
Unit tests for Paradox-HyperEngine with Self-Contained Mock Range Server
"""

import argparse
import hashlib
import io
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hyper_engine import (
    AriaBackend,
    HyperEngine,
    compute_sha256,
    download,
    download_batch,
    format_bytes,
    format_speed,
)
from hyper_engine.cli import cmd_doctor, print_progress_bar
from hyper_engine.utils import probe_http_resource

PAYLOAD_DATA = b"PARADOX_HYPERENGINE_SECRET_DATA_" * 1024  # 32 KB


class MockRangeHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Quiet logs during testing

    def do_HEAD(self):
        if self.path == "/no-ranges.bin":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(PAYLOAD_DATA)))
            self.send_header("Accept-Ranges", "none")
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(PAYLOAD_DATA)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

    def do_GET(self):
        range_header = self.headers.get("Range")
        if (
            self.path == "/no-ranges.bin"
            or not range_header
            or not range_header.startswith("bytes=")
        ):
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(PAYLOAD_DATA)))
            self.send_header("Accept-Ranges", "none" if self.path == "/no-ranges.bin" else "bytes")
            self.end_headers()
            self.wfile.write(PAYLOAD_DATA)
            return

        parts = range_header.replace("bytes=", "").split("-")
        start = int(parts[0]) if parts[0] else 0
        end = int(parts[1]) if parts[1] else len(PAYLOAD_DATA) - 1
        chunk = PAYLOAD_DATA[start : end + 1]

        self.send_response(206)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(chunk)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(PAYLOAD_DATA)}")
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.wfile.write(chunk)


class TestHyperEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), MockRangeHTTPHandler)
        cls.port = cls.server.server_address[1]
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.port}/asset.bin"
        cls.no_range_url = f"http://127.0.0.1:{cls.port}/no-ranges.bin"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.engine = HyperEngine()
        self.temp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_format_helpers(self):
        self.assertEqual(format_bytes(1024), "1.00 KB")
        self.assertEqual(format_bytes(1048576), "1.00 MB")
        self.assertEqual(format_bytes(1073741824), "1.00 GB")
        self.assertEqual(format_speed(5242880), "5.00 MB/s")

    def test_sha256_computation(self):
        sample_file = Path(self.temp_dir.name) / "test.txt"
        sample_file.write_bytes(b"hello world")
        h = compute_sha256(sample_file)
        self.assertEqual(h, "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9")

    def test_probe_resource(self):
        length, ranges, final_url = probe_http_resource(self.base_url)
        self.assertEqual(length, len(PAYLOAD_DATA))
        self.assertTrue(ranges)
        self.assertIn("127.0.0.1", final_url)

    def test_probe_resource_failure(self):
        length, ranges, final_url = probe_http_resource("http://127.0.0.1:99999/invalid")
        self.assertEqual(length, 0)
        self.assertFalse(ranges)

    def test_download_segmented_and_checksum(self):
        dest = Path(self.temp_dir.name) / "downloaded.bin"
        expected_sha = hashlib.sha256(PAYLOAD_DATA).hexdigest()

        progress_calls = []

        def on_prog(cur, tot, spd):
            progress_calls.append((cur, tot, spd))

        saved = self.engine.download(
            self.base_url, dest=dest, sha256=expected_sha, connections=4, on_progress=on_prog
        )
        self.assertTrue(saved.exists())
        self.assertEqual(saved.stat().st_size, len(PAYLOAD_DATA))
        self.assertEqual(saved.read_bytes(), PAYLOAD_DATA)
        self.assertTrue(len(progress_calls) > 0)

    def test_download_checksum_mismatch(self):
        dest = Path(self.temp_dir.name) / "bad_checksum.bin"
        fake_sha = "0000000000000000000000000000000000000000000000000000000000000000"

        with self.assertRaises(ValueError):
            self.engine.download(self.base_url, dest=dest, sha256=fake_sha, connections=2)

        self.assertFalse(dest.exists(), "File should be deleted on checksum failure")

    def test_download_no_ranges_fallback(self):
        dest = Path(self.temp_dir.name) / "single_stream.bin"
        saved = self.engine.download(self.no_range_url, dest=dest, connections=4)
        self.assertTrue(saved.exists())
        self.assertEqual(saved.stat().st_size, len(PAYLOAD_DATA))

    def test_download_batch(self):
        out_dir = Path(self.temp_dir.name) / "batch_out"
        urls = [self.base_url, self.no_range_url]

        completed_items = []

        def on_item(url, path, success):
            completed_items.append((url, success))

        results = self.engine.download_batch(
            urls, dest_dir=out_dir, max_concurrency=2, on_item_complete=on_item
        )
        self.assertEqual(len(results), 2)
        self.assertEqual(len(completed_items), 2)
        for p in results.values():
            self.assertIsNotNone(p)
            self.assertTrue(p.exists())

    def test_convenience_api(self):
        dest = Path(self.temp_dir.name) / "convenience.bin"
        saved = download(self.base_url, dest=dest)
        self.assertTrue(saved.exists())

        out_dir = Path(self.temp_dir.name) / "convenience_batch"
        batch_res = download_batch([self.base_url], dest_dir=out_dir)
        self.assertEqual(len(batch_res), 1)

    def test_aria_backend_unavailable(self):
        backend = AriaBackend(aria_bin="/non/existent/aria2c")
        self.assertFalse(backend.is_available())
        with self.assertRaises(RuntimeError):
            backend.download("http://example.com", Path(self.temp_dir.name) / "test.bin")

    def test_aria_backend_mock_run(self):
        backend = AriaBackend(aria_bin="/mock/aria2c")
        backend.is_available = MagicMock(return_value=True)

        target = Path(self.temp_dir.name) / "aria_target.bin"

        def fake_popen(cmd, **kwargs):
            mock_proc = MagicMock()
            mock_proc.communicate.return_value = ("", "")
            mock_proc.returncode = 0
            # Create file to simulate successful aria download
            target.write_bytes(PAYLOAD_DATA)
            return mock_proc

        with patch("subprocess.Popen", side_effect=fake_popen):
            res = backend.download(self.base_url, dest_path=target)
            self.assertTrue(res)

    def test_cli_progress_bar(self):
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            print_progress_bar(500, 1000, 250000)
            output = buf.getvalue()
            self.assertIn("50.0%", output)

    def test_cli_doctor(self):
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            args = argparse.Namespace()
            cmd_doctor(args)
            output = buf.getvalue()
            self.assertIn("Diagnostics", output)


if __name__ == "__main__":
    unittest.main()
