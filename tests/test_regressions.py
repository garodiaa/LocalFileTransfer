"""
Regression tests. Run from the project root with:

    python -m unittest discover tests

Everything is written to a temp folder, so your real config.json is not touched.
"""

import http.client
import io
import json
import ntpath
import os
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module
import config
import network
import server


class TempConfigTestCase(unittest.TestCase):
    """Points the config, upload folder and thumbnail cache at a temp folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "uploads")
        os.makedirs(self.root)
        self.config_file = os.path.join(tmp.name, "config.json")

        for target, name, value in (
            (config, "CONFIG_FILE", self.config_file),
            (config, "_config", None),
            (app_module, "_thumb_cache_dir", os.path.join(tmp.name, "thumbs")),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        config.load_config()
        config.update_config({"upload_folder": self.root})
        self.app = app_module.create_app()
        self.client = self.app.test_client()

    def start_server(self):
        server = network.create_server("127.0.0.1", 0, self.app)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            thread.join()

        self.addCleanup(stop)
        return server.port


class ConcurrentUploadTests(TempConfigTestCase):
    SIZE = 4 * 1024 * 1024
    COUNT = 5

    def upload_all(self):
        """Upload COUNT different files named image.jpg at once, over real HTTP."""
        port = self.start_server()
        results = [None] * self.COUNT
        # Release all requests together to make a collision likely
        barrier = threading.Barrier(self.COUNT)

        def upload(i):
            head = (
                b'--XX\r\nContent-Disposition: form-data; name="file"; '
                b'filename="image.jpg"\r\n\r\n'
            )
            body = head + bytes([65 + i]) * self.SIZE + b"\r\n--XX--\r\n"
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            try:
                barrier.wait()
                conn.request("POST", "/api/upload", body, {
                    "Content-Type": "multipart/form-data; boundary=XX",
                })
                response = conn.getresponse()
                results[i] = (response.status, json.loads(response.read()))
            finally:
                conn.close()

        threads = [threading.Thread(target=upload, args=(i,)) for i in range(self.COUNT)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return results

    def read(self, name):
        with open(os.path.join(self.root, name), "rb") as f:
            return f.read()

    def test_same_name_uploads_are_all_kept_intact(self):
        results = self.upload_all()
        self.assertEqual([r[0] for r in results], [200] * self.COUNT)
        self.assertEqual(len(os.listdir(self.root)), self.COUNT)
        for i, (_, body) in enumerate(results):
            # assertTrue avoids printing megabytes on failure
            self.assertTrue(self.read(body["filename"]) == bytes([65 + i]) * self.SIZE)

    def test_overwrite_mode_leaves_one_intact_file(self):
        config.update_config({"overwrite_existing": True})
        results = self.upload_all()
        self.assertEqual([r[0] for r in results], [200] * self.COUNT)
        self.assertEqual(os.listdir(self.root), ["image.jpg"])
        data = self.read("image.jpg")
        self.assertEqual(len(data), self.SIZE)
        self.assertEqual(len(set(data)), 1)


class PortTests(TempConfigTestCase):
    def test_port_in_use_is_detected(self):
        for reuse in (False, True):
            with self.subTest(other_program_uses_reuseaddr=reuse), socket.socket() as other:
                if reuse:
                    other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                other.bind(("0.0.0.0", 0))
                other.listen()
                port = other.getsockname()[1]
                self.assertFalse(network.is_port_available(port))
                with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(OSError):
                    network.create_server("0.0.0.0", port, self.app)

    def test_alternative_port_is_found_above_8100(self):
        with mock.patch.object(network, "is_port_available", side_effect=lambda p, h: p == 9003):
            self.assertEqual(network.find_available_port(9001), 9003)
        self.assertIsNone(network.find_available_port(65536))

    def test_server_can_restart_while_a_client_is_connected(self):
        server = network.create_server("0.0.0.0", 0, self.app)
        port = server.port
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        # Connected but idle, so the server side of the connection stays open
        client = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.addCleanup(client.close)
        server.shutdown()
        thread.join()

        self.assertTrue(network.is_port_available(port))
        network.create_server("0.0.0.0", port, self.app).server_close()


class SafePathTests(unittest.TestCase):
    def test_paths_inside_and_outside_a_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(os.path.realpath(tmp), "photos")
            os.makedirs(root)
            self.assertEqual(app_module._safe_path(root, "a/b.jpg"), os.path.join(root, "a", "b.jpg"))
            self.assertEqual(app_module._safe_path(root, ""), root)
            self.assertIsNone(app_module._safe_path(root, "../other"))
            # A sibling folder that shares the root's name as a prefix
            self.assertIsNone(app_module._safe_path(root, "../photos-private/x.jpg"))

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_drive_and_network_share_roots(self):
        # Resolve paths by text only, so the test needs no real D: drive or share
        with mock.patch.object(app_module.os.path, "realpath", ntpath.normpath):
            self.assertEqual(app_module._safe_path("D:\\", "Photos/a.jpg"), "D:\\Photos\\a.jpg")
            self.assertIsNone(app_module._safe_path("D:\\", "C:\\Windows"))
            self.assertEqual(app_module._safe_path("\\\\pc\\share", "a.jpg"), "\\\\pc\\share\\a.jpg")
            self.assertIsNone(app_module._safe_path("\\\\pc\\share", "C:\\Windows"))


class StaleUploadCleanupTests(TempConfigTestCase):
    def test_only_own_temp_files_near_the_root_are_removed(self):
        def create(*parts):
            path = os.path.join(self.root, *parts)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()
            return path

        removed = [create(".a.jpg.uploading"), create("trip", ".b.jpg.uploading")]
        kept = [
            create("photo.jpg"),
            create("notes.uploading"),
            # Not searched: walking a whole drive would freeze startup
            create("trip", "day 1", ".c.jpg.uploading"),
        ]
        app_module.create_app()
        self.assertEqual([p for p in removed if os.path.exists(p)], [])
        self.assertEqual([p for p in kept if not os.path.exists(p)], [])


class ConfigValidationTests(TempConfigTestCase):
    def test_invalid_settings_are_rejected_and_not_saved(self):
        before = config.get_config()
        for updates in (
            {"max_upload_size_mb": "abc"},
            {"max_upload_size_mb": 0},
            {"max_upload_size_mb": True},
            {"max_upload_size_mb": None},
            {"concurrent_uploads": 1000},
            {"overwrite_existing": "false"},
            {"pin": 1234},
            {"concurrent_uploads": 2, "pin": None},  # one bad value rejects them all
            ["pin"],
        ):
            with self.subTest(updates=updates):
                response = self.client.post("/api/config", json=updates)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.get_json())
                self.assertEqual(config.get_config(), before)

    def test_valid_settings_are_saved(self):
        updates = {"max_upload_size_mb": 2048, "concurrent_uploads": 5, "overwrite_existing": True, "pin": ""}
        self.assertEqual(self.client.post("/api/config", json=updates).status_code, 200)
        with open(self.config_file, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual({k: saved[k] for k in updates}, updates)

    def test_bad_value_already_in_config_file_falls_back_to_default(self):
        with open(self.config_file, "w", encoding="utf-8") as f:
            json.dump({"upload_folder": self.root, "max_upload_size_mb": "abc", "port": 9000}, f)
        loaded = config.load_config()
        self.assertEqual(loaded["max_upload_size_mb"], 8192)
        self.assertEqual(loaded["port"], 9000)

        response = app_module.create_app().test_client().post(
            "/api/upload", data={"file": (io.BytesIO(b"x"), "a.txt")},
        )
        self.assertEqual(response.status_code, 200)


class PingTests(TempConfigTestCase):
    def test_ping_works_without_the_pin(self):
        config.update_config({"pin": "1234"})
        self.assertEqual(self.client.get("/api/ping").status_code, 204)
        self.assertEqual(self.client.get("/api/stats").status_code, 401)


class DesktopLogTests(TempConfigTestCase):
    def test_server_threads_can_log_while_the_window_is_busy(self):
        handlers = server.logger.handlers[:]
        self.addCleanup(lambda: setattr(server.logger, "handlers", handlers))
        window = server.ServerApp()
        self.addCleanup(window.destroy)
        finished = []

        def busy():
            # Runs on the window's thread, so the window cannot respond meanwhile
            thread = threading.Thread(target=server.logger.info, args=("from a server thread",), daemon=True)
            thread.start()
            thread.join(3)
            finished.append(not thread.is_alive())
            window.after(300, window.quit)

        window.after(10, busy)
        window.mainloop()
        self.assertEqual(finished, [True])
        self.assertIn("from a server thread", window.log_text.get("1.0", "end"))


if __name__ == "__main__":
    unittest.main()
