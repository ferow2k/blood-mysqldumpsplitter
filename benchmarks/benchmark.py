"""Compare this build with the original Bash script and optionally another build."""
import argparse
import gzip
import os
from pathlib import Path
import random
import re
import shutil
import statistics
import subprocess
import tempfile
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("original", type=Path, help="path to mysqldumpsplitter.sh")
parser.add_argument("baseline", type=Path, nargs="?", help="previous Blood executable")
args = parser.parse_args()
ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = [["/bin/bash", args.original.resolve()], [ROOT / "mysqldumpsplitter"]]
if args.baseline:
    PROGRAMS.append([args.baseline.resolve()])
HEADER = b"-- MySQL dump\n" + b"SET NAMES utf8mb4;\n" * 16
MARKER = b"-- Table structure for table "


def fixture(count):
    rng = random.Random(42)
    tables = {}
    for i in range(count):
        name = f"t{i:03}"
        ident = f"`{name}`".encode()
        sql = bytearray(MARKER + ident + b"\nCREATE TABLE " + ident + b" (v TEXT);\n")
        for _ in range(1024 // count):
            sql.extend(b"INSERT INTO " + ident + b" VALUES ('" + rng.getrandbits(65536).to_bytes(8192, "big").hex().encode() + b"');\n")
        tables[name] = bytes(sql)
    return tables


def bench(root, tables, mode, compressed):
    codec = "gzip" if compressed else "none"
    src = "dump.sql.gz" if compressed else "dump.sql"
    args = ["-S", src, "-D", codec, "-C", codec]
    selected = tables
    if mode == "desc":
        args += ["--desc"]
    else:
        args += ["-E", mode]
        if mode == "TABLE":
            name = sorted(tables)[-1]
            selected = {name: tables[name]}
            args += ["-M", name]
    times = [[] for _ in PROGRAMS]
    for trial in range(4):
        for step in range(len(PROGRAMS)):
            idx = (trial + step) % len(PROGRAMS)
            start = time.perf_counter()
            result = subprocess.run(PROGRAMS[idx] + args, cwd=root, capture_output=True,
                                    env=dict(os.environ, TERM="xterm", LC_ALL="C"), check=True)
            elapsed = time.perf_counter() - start
            if trial:
                times[idx].append(elapsed * 1000)
            out = root / "out"
            if mode == "desc":
                assert re.findall(r"\bt\d{3}\b", result.stdout.decode()) == list(tables), result
            else:
                ext = ".sql.gz" if compressed else ".sql"
                assert sorted(p.name for p in out.glob("t*")) == sorted(k + ext for k in selected), result
                for name, expected in selected.items():
                    data = (out / (name + ext)).read_bytes()
                    if compressed:
                        data = gzip.decompress(data)
                    # Bash adds a banner and includes the next table's marker.
                    assert data.startswith(HEADER)
                    body = data[data.index(MARKER):]
                    if idx == 0 and body != expected:
                        next_name = f"t{int(name[1:]) + 1:03}"
                        assert body == expected + MARKER + f"`{next_name}`\n".encode()
                    else:
                        assert body == expected
            if out.exists():
                shutil.rmtree(out)
    a, b, *baseline = map(statistics.median, times)
    extra = f" previous {baseline[0]:.2f} ms {baseline[0]/b:.2f}x" if baseline else ""
    print(f"{len(tables):2} {mode:10} {codec:5} Bash {a:.2f} ms Blood {b:.2f} ms {a/b:.2f}x{extra}", flush=True)


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    for count in (4, 32, 8):
        tables = fixture(count)
        data = HEADER + b"".join(tables.values())
        (root / "dump.sql").write_bytes(data)
        print("SQL bytes:", len(data), flush=True)
        if count == 32:
            bench(root, tables, "desc", False)
            bench(root, tables, "TABLE", False)
        if count == 8:
            packed = gzip.compress(data, compresslevel=6)
            print("gzip bytes:", len(packed), flush=True)
            (root / "dump.sql.gz").write_bytes(packed)
            bench(root, tables, "TABLE", True)
        bench(root, tables, "ALLTABLES", count == 8)
