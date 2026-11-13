"""
Unit tests for Paradox-HyperEngine with Self-Contained Mock Range Server
"""

import sys
import unittest
import tempfile
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hyper_engine import HyperEngine, format_bytes, format_speed, compute_sha256
from hyper_engine.utils import probe_http_resource

PAYLOAD_DATA = b"PARADOX_HYPERENGINE_SECRET_DATA_" * 1024  # 32 KB

class MockRangeHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Quiet logs during testing

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(PAYLOAD_DATA)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

    def do_GET(self):
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            parts = range_header.replace("bytes=", "").split("-")
            start = int(parts[0]) if parts[0] else 0
            end = int(parts[1]) if parts[1] else len(PAYLOAD_DATA) - 1
            chunk = PAYLOAD_DATA[start:end + 1]

            self.send_response(206)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(chunk)))
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(PAYLOAD_DATA)}")
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(chunk)
        else:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(PAYLOAD_DATA)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(PAYLOAD_DATA)

class TestHyperEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), MockRangeHTTPHandler)
        cls.port = cls.server.server_address[1]
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.port}/asset.bin"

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

    def test_download_segmented_and_checksum(self):
        dest = Path(self.temp_dir.name) / "downloaded.bin"
        import hashlib
        expected_sha = hashlib.sha256(PAYLOAD_DATA).hexdigest()

        saved = self.engine.download(self.base_url, dest=dest, sha256=expected_sha, connections=4)
        self.assertTrue(saved.exists())
        self.assertEqual(saved.stat().st_size, len(PAYLOAD_DATA))
        self.assertEqual(saved.read_bytes(), PAYLOAD_DATA)

if __name__ == "__main__":
    unittest.main()
