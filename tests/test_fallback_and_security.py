"""Regression tests for FallbackBackend, probe_http_resource, AriaBackend security, and CLI."""

import argparse
import hashlib
import io
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

from hyper_engine import AriaBackend, HyperEngine
from hyper_engine.cli import cmd_batch, cmd_download, main
from hyper_engine.fallback_backend import FallbackBackend
from hyper_engine.utils import probe_http_resource

LARGE_PAYLOAD = b"PARADOX_SEGMENTED_TEST_BLOCK_01_" * (40 * 1024)  # 1.25 MB (> 1 MB threshold)


class EdgeCaseHTTPHandler(BaseHTTPRequestHandler):
    flaky_lock = threading.Lock()
    flaky_calls = 0

    def log_message(self, format, *args):
        pass

    def do_HEAD(self):
        if self.path == "/head-405-star":
            self.send_response(405)
            self.end_headers()
            return
        if self.path == "/head-405-200":
            self.send_response(405)
            self.end_headers()
            return
        if self.path == "/not-found":
            self.send_response(404)
            self.end_headers()
            return
        if self.path == "/empty.bin":
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.send_header("Accept-Ranges", "none")
            self.end_headers()
            return
        if self.path == "/bad-cl":
            self.send_response(200)
            self.send_header("Content-Length", "not-a-number")
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(LARGE_PAYLOAD)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

    def do_GET(self):
        if self.path == "/head-405-star":
            self.send_response(206)
            self.send_header("Content-Length", "1")
            self.send_header("Content-Range", "bytes 0-0/*")
            self.end_headers()
            self.wfile.write(b"X")
            return

        if self.path == "/head-405-200":
            self.send_response(200)
            self.send_header("Content-Length", str(len(LARGE_PAYLOAD)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(LARGE_PAYLOAD)
            return

        if self.path == "/not-found":
            body = b"404 not found body"
            self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/empty.bin":
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if self.path == "/ignores-range":
            self.send_response(200)
            self.send_header("Content-Length", str(len(LARGE_PAYLOAD)))
            self.end_headers()
            self.wfile.write(LARGE_PAYLOAD)
            return

        if self.path == "/truncated-206":
            rh = self.headers.get("Range", "")
            s_str, e_str = rh.replace("bytes=", "").split("-")
            start = int(s_str)
            end = int(e_str)
            half_len = max(1, (end - start + 1) // 2)
            chunk = LARGE_PAYLOAD[start : start + half_len]
            self.send_response(206)
            self.send_header("Content-Length", str(len(chunk)))
            self.send_header(
                "Content-Range", f"bytes {start}-{start + len(chunk) - 1}/{len(LARGE_PAYLOAD)}"
            )
            self.end_headers()
            self.wfile.write(chunk)
            return

        if self.path == "/flaky-range":
            rh = self.headers.get("Range", "")
            s_str, e_str = rh.replace("bytes=", "").split("-")
            start = int(s_str)
            end = int(e_str)
            with EdgeCaseHTTPHandler.flaky_lock:
                EdgeCaseHTTPHandler.flaky_calls += 1
                call_num = EdgeCaseHTTPHandler.flaky_calls
            if call_num == 1:
                # First request returns a truncated 206 so retry path is exercised
                short = LARGE_PAYLOAD[start : start + 1024]
                self.send_response(206)
                self.send_header("Content-Length", str(len(short)))
                self.send_header(
                    "Content-Range", f"bytes {start}-{start + len(short) - 1}/{len(LARGE_PAYLOAD)}"
                )
                self.end_headers()
                self.wfile.write(short)
                return
            chunk = LARGE_PAYLOAD[start : end + 1]
            self.send_response(206)
            self.send_header("Content-Length", str(len(chunk)))
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(LARGE_PAYLOAD)}")
            self.end_headers()
            self.wfile.write(chunk)
            return

        # Standard valid range or full GET
        rh = self.headers.get("Range")
        if not rh or not rh.startswith("bytes="):
            self.send_response(200)
            self.send_header("Content-Length", str(len(LARGE_PAYLOAD)))
            self.end_headers()
            self.wfile.write(LARGE_PAYLOAD)
            return

        s_str, e_str = rh.replace("bytes=", "").split("-")
        start = int(s_str) if s_str else 0
        end = int(e_str) if e_str else len(LARGE_PAYLOAD) - 1
        chunk = LARGE_PAYLOAD[start : end + 1]
        self.send_response(206)
        self.send_header("Content-Length", str(len(chunk)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(LARGE_PAYLOAD)}")
        self.end_headers()
        self.wfile.write(chunk)


class TestFallbackAndSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), EdgeCaseHTTPHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def test_probe_unknown_total_and_error_status(self):
        length, ranges, _ = probe_http_resource(self._url("/head-405-star"))
        self.assertEqual(length, 0)
        self.assertFalse(ranges)

        length_404, ranges_404, _ = probe_http_resource(self._url("/not-found"))
        self.assertEqual(length_404, 0)
        self.assertFalse(ranges_404)

        length_200, ranges_200, _ = probe_http_resource(self._url("/head-405-200"))
        self.assertEqual(length_200, len(LARGE_PAYLOAD))
        self.assertFalse(ranges_200)

        length_bad, ranges_bad, _ = probe_http_resource(self._url("/bad-cl"))
        self.assertEqual(length_bad, 0)
        self.assertTrue(ranges_bad)

    def test_segmented_fallback_download_and_progress(self):
        fb = FallbackBackend()
        dest = self.tmp_path / "segmented.bin"
        progress = []
        ok = fb.download(
            self._url("/large.bin"),
            dest,
            connections=4,
            on_progress=lambda cur, tot, spd: progress.append((cur, tot, spd)),
        )
        self.assertTrue(ok)
        self.assertEqual(dest.read_bytes(), LARGE_PAYLOAD)
        self.assertFalse(dest.with_suffix(".bin.hyperpart").exists())
        self.assertTrue(progress)
        self.assertTrue(all(cur <= tot for cur, tot, _ in progress))
        self.assertEqual(progress[-1][0], len(LARGE_PAYLOAD))

    def test_segmented_server_ignoring_range_falls_back_to_single_stream(self):
        fb = FallbackBackend()
        dest = self.tmp_path / "ignores_range.bin"
        ok = fb.download(self._url("/ignores-range"), dest, connections=4)
        self.assertTrue(ok)
        self.assertEqual(dest.read_bytes(), LARGE_PAYLOAD)

    def test_segmented_truncated_206_never_writes_corrupt_file(self):
        fb = FallbackBackend()
        dest = self.tmp_path / "truncated.bin"
        with patch("hyper_engine.fallback_backend.time.sleep"):
            ok = fb.download(self._url("/truncated-206"), dest, connections=2)
        self.assertFalse(ok)
        self.assertFalse(dest.exists())
        self.assertFalse(dest.with_suffix(".bin.hyperpart").exists())

    def test_segmented_retry_keeps_progress_accurate(self):
        EdgeCaseHTTPHandler.flaky_calls = 0
        fb = FallbackBackend()
        dest = self.tmp_path / "flaky.bin"
        progress = []
        with patch("hyper_engine.fallback_backend.time.sleep"):
            ok = fb.download(
                self._url("/flaky-range"),
                dest,
                connections=2,
                on_progress=lambda cur, tot, spd: progress.append((cur, tot)),
            )
        self.assertTrue(ok)
        self.assertEqual(dest.read_bytes(), LARGE_PAYLOAD)
        self.assertTrue(all(cur <= tot for cur, tot in progress))
        self.assertEqual(progress[-1][0], len(LARGE_PAYLOAD))

    def test_single_stream_empty_file_succeeds(self):
        fb = FallbackBackend()
        dest = self.tmp_path / "empty.bin"
        ok = fb.download(self._url("/empty.bin"), dest, connections=1)
        self.assertTrue(ok)
        self.assertTrue(dest.exists())
        self.assertEqual(dest.stat().st_size, 0)

    def test_aria_backend_tls_default_clamp_and_header_validation(self):
        backend = AriaBackend(aria_bin="/mock/aria2c")
        backend.is_available = MagicMock(return_value=True)
        target = self.tmp_path / "aria_tls.bin"
        captured_cmds = []

        def fake_popen(cmd, **kwargs):
            captured_cmds.append(cmd)
            proc = MagicMock()
            proc.communicate.return_value = ("", "")
            proc.returncode = 0
            target.write_bytes(b"data")
            return proc

        with patch("subprocess.Popen", side_effect=fake_popen):
            self.assertTrue(
                backend.download(self._url("/empty.bin"), target, connections=32, split=99)
            )
            self.assertIn("--check-certificate=true", captured_cmds[0])
            self.assertIn("-x16", captured_cmds[0])
            self.assertIn("-s16", captured_cmds[0])

            self.assertTrue(backend.download(self._url("/empty.bin"), target, verify_ssl=False))
            self.assertIn("--check-certificate=false", captured_cmds[1])

        with self.assertRaises(ValueError):
            backend.download(self._url("/empty.bin"), target, headers={"X-Bad": "a\r\nInjected: 1"})

    def test_engine_trailing_slash_dir_batch_collision_and_fallback_tracking(self):
        engine = HyperEngine(prefer_native=True, aria_bin="/non/existent/aria2c")
        dir_arg = f"{self.tmp_path / 'new_subdir'}{os.sep}"
        saved = engine.download(
            self._url("/large.bin?token=abc"),
            dest=dir_arg,
            sha256=hashlib.sha256(LARGE_PAYLOAD).hexdigest(),
            connections=4,
        )
        self.assertEqual(saved.name, "large.bin")
        self.assertEqual(saved.parent.name, "new_subdir")
        self.assertEqual(engine.last_used_backend, "python_segmented_fallback")

        # Batch with colliding filenames from different URL paths
        batch_dir = self.tmp_path / "batch_collisions"
        res = engine.download_batch(
            [self._url("/v1/asset.bin"), self._url("/v2/asset.bin")],
            dest_dir=batch_dir,
            max_concurrency=2,
        )
        self.assertEqual(len(res), 2)
        paths = list(res.values())
        self.assertTrue(all(p is not None and p.exists() for p in paths))
        self.assertEqual(len({p.name for p in paths}), 2)

        with self.assertRaises(ValueError):
            HyperEngine(max_connections=0)
        with self.assertRaises(ValueError):
            engine.download(self._url("/large.bin"), self.tmp_path / "x.bin", connections=0)
        with self.assertRaises(ValueError):
            engine.download_batch([self._url("/large.bin")], batch_dir, max_concurrency=0)

    def test_cli_download_and_batch_exit_codes(self):
        out_file = self.tmp_path / "cli_dl.bin"
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            cmd_download(
                argparse.Namespace(
                    url=self._url("/head-405-200"),
                    output=str(out_file),
                    connections=2,
                    sha256=hashlib.sha256(LARGE_PAYLOAD).hexdigest(),
                    insecure=False,
                )
            )
        self.assertEqual(out_file.read_bytes(), LARGE_PAYLOAD)

        urls_file = self.tmp_path / "urls.txt"
        urls_file.write_text(f"{self._url('/head-405-200')}\n{self._url('/not-found')}\n")
        batch_out = self.tmp_path / "cli_batch"
        with patch("sys.stdout", io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                cmd_batch(
                    argparse.Namespace(
                        file=str(urls_file),
                        dir=str(batch_out),
                        concurrency=2,
                        connections=2,
                        insecure=False,
                    )
                )
        self.assertEqual(cm.exception.code, 1)

        with patch("sys.argv", ["hyperengine", "doctor"]), patch("sys.stdout", io.StringIO()):
            main()
