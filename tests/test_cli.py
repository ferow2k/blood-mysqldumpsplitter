"""Integration tests against the built executable. Run with make test."""
import bz2
import gzip
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


BIN = Path(__file__).resolve().parents[1] / "mysqldumpsplitter"
HEADER = b"-- MySQL dump\r\nSET NAMES utf8mb4;\r\n"
DB = b"-- Current Database: `shop`\nUSE `shop`;\n"
ITEMS = b"-- Table structure for table `items`\nINSERT INTO items VALUES (1);\n"
ORDERS = b"-- Table structure for table `orders`\nCREATE TABLE orders (id int);\n"
OTHER = b"-- Current Database: `other`\nUSE `other`;\n"
LOG = b"-- Table structure for table `log`\nSELECT 1;"
DUMP = HEADER + DB + ITEMS + ORDERS + OTHER + LOG


class Split(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "dump file.sql").write_bytes(DUMP)

    def cli(self, *args, data=None, ok=True):
        result = subprocess.run([BIN, *args], input=data, cwd=self.root,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout

    def test_modes(self):
        for mode, match, expected in [
            ("DB", "other", {"other": OTHER + LOG}),
            ("ALLDBS", "", {"shop": DB + ITEMS + ORDERS, "other": OTHER + LOG}),
            ("TABLE", "items", {"items": ITEMS}),
            ("ALLTABLES", "", {"items": ITEMS, "orders": ORDERS, "log": LOG}),
            ("REGEXP", "(items|log)$", {"items": ITEMS, "log": LOG}),
            ("DBTABLE", "shop.*", {"items": ITEMS, "orders": ORDERS}),
            ("DBTABLES", "shop.or.*", {"orders": ORDERS}),
        ]:
            with self.subTest(mode=mode):
                self.cli("--source", "dump file.sql", "--extract", mode, "--match_str",
                         match, "--output_dir", mode, "--compression", "none")
                self.assertEqual({f.stem: f.read_bytes() for f in (self.root / mode).iterdir()},
                                 {name: HEADER + sql for name, sql in expected.items()})

    def test_config_and_listing(self):
        (self.root / "config").write_text("SOURCE='dump file.sql'\nEXTRACT=TABLE\nMATCH_STR=log\n")
        self.cli("--config", "config")
        self.assertEqual(gzip.decompress((self.root / "out/log.sql.gz").read_bytes()), HEADER + LOG)
        listing = self.cli("--desc", "-S", "-", data=DUMP)
        self.assertIn(b"shop\n\t\titems\n\t\torders\n", listing)
        self.assertTrue(listing.endswith(b"other\n\t\tlog\n"))

    def test_codecs(self):
        for codec, ext, lib in [("gzip", "gz", gzip), ("bzip2", "bz2", bz2), ("xz", "xz", lzma),
                                ("pigz", "gz", gzip), ("pxz", "xz", lzma)]:
            if not shutil.which(codec):
                continue
            with self.subTest(codec=codec):
                src = f"in.sql.{ext}"
                (self.root / src).write_bytes(lib.compress(DUMP))
                self.cli("-S", src, "-E", "ALLTABLES", "-C", codec, "-O", codec)
                self.assertEqual(lib.decompress((self.root / codec / f"log.sql.{ext}").read_bytes()),
                                 HEADER + LOG)

    def test_boundaries_and_binary(self):
        before = HEADER + ITEMS
        payload = b"\xff\0" + b"x" * (4 * 262144 - len(before) - 13) + b"\n"
        self.cli("-S", "-", "-E", "ALLTABLES", "-C", "none", data=before + payload + LOG)
        self.assertEqual((self.root / "out/items.sql").read_bytes(), before + payload)
        self.assertEqual((self.root / "out/log.sql").read_bytes(), HEADER + LOG)

    def test_parallel_gzip_and_native_readback(self):
        # Wrap the ring twice, then finish with a partial block and a small table.
        payload = os.urandom(9 * 1024 * 1024 + 37).replace(b"\n", b"!") + b"\n"
        sql = HEADER + ITEMS + payload
        self.cli("-S", "-", "-E", "ALLTABLES", data=sql + LOG)
        packed = self.root / "out/items.sql.gz"
        self.assertEqual(gzip.decompress(packed.read_bytes()), sql)
        self.assertEqual(gzip.decompress((self.root / "out/log.sql.gz").read_bytes()), HEADER + LOG)
        self.cli("-S", str(packed), "-E", "TABLE", "-M", "items", "-C", "none")
        self.assertEqual((self.root / "out/items.sql").read_bytes(), sql)
        self.cli("-S", "-", "-E", "ALLTABLES", "--fast", "-O", "fast", data=sql + LOG)
        self.assertEqual(gzip.decompress((self.root / "fast/items.sql.gz").read_bytes()), sql)
        self.assertEqual(gzip.decompress((self.root / "fast/log.sql.gz").read_bytes()), HEADER + LOG)
        self.cli("-S", "-", "-E", "ALLTABLES", "--fast", "-C", "none", data=LOG, ok=False)

    def test_early_exit_without_eof(self):
        for mode, name, expected in [("TABLE", "items", HEADER + ITEMS),
                                     ("DB", "shop", HEADER + DB + ITEMS + ORDERS)]:
            with subprocess.Popen([BIN, "-S", "-", "-E", mode, "-M", name, "-C", "none"],
                                  stdin=subprocess.PIPE, cwd=self.root, stderr=subprocess.PIPE) as child:
                try:
                    child.stdin.write(DUMP)
                    child.stdin.flush()
                    self.assertEqual(child.wait(timeout=5), 0)
                finally:
                    if child.poll() is None:
                        child.kill()
            self.assertEqual((self.root / f"out/{name}.sql").read_bytes(), expected)

    def test_truncated_gzip(self):
        self.cli("-S", "-", "-D", "gzip", "-E", "ALLTABLES",
                 data=gzip.compress(HEADER + LOG)[:-6], ok=False)
        self.assertFalse(list((self.root / "out").iterdir()))

    def test_errors(self):
        for value in ["absent", "["]:
            self.cli("-S", "-", "-E", "REGEXP", "-M", value, data=DUMP, ok=False)
        self.cli("-S", "-", "-D", "gzip", "-E", "ALLDBS", data=b"not gzip", ok=False)
        self.cli("-S", "-", "-E", "ALLTABLES", data=LOG.replace(b"log", b"../bad"), ok=False)
        self.assertFalse((self.root / "bad.sql.gz").exists())
        self.cli("-S", "-", "-E", "ALLTABLES", "-C", "none", data=LOG, ok=True)
        self.cli("-S", "-", "-E", "ALLTABLES", "-C", "none", data=LOG + b"changed", ok=False)
        self.assertEqual((self.root / "out/log.sql").read_bytes(), LOG)
        self.assertFalse(list((self.root / "out").glob("*.part.*")))


if __name__ == "__main__":
    unittest.main()
