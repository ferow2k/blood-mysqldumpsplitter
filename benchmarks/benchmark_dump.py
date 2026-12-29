"""Compare two Blood binaries on a local .sql or .sql.zst without logging SQL."""
import argparse
import gzip
import hashlib
import re
import statistics
from pathlib import Path
import subprocess
import tempfile
import time


def digest(path):
    result = hashlib.sha256()
    with gzip.open(path, "rb") as stream:
        while chunk := stream.read(1024 * 1024):
            result.update(chunk)
    return result.digest()


def compare(root, src, binaries):
    lengths = {}
    current = None
    database = ""
    db_marker = b"-- Current Database: `"
    marker = b"-- Table structure for table `"
    with src.open("rb") as stream:
        for line in stream:
            if line.startswith(db_marker):
                database = line.rstrip()[len(db_marker):-1].replace(b"``", b"`").decode()
                current = None
            elif line.startswith(marker):
                current = (database, line.rstrip()[len(marker):-1].replace(b"``", b"`").decode())
                if current in lengths:
                    raise ValueError("Duplicate table in one database")
                lengths[current] = 0
            if current is not None:
                lengths[current] += len(line)
    print(src.stat().st_size, "bytes,", len(lengths), "tables", flush=True)
    for label, (db, name) in [("first", next(iter(lengths))), ("largest", max(lengths, key=lengths.get))]:
        mode, pattern = "TABLE", name
        if sum(table == name for _, table in lengths) > 1:
            mode, pattern = "DBTABLE", f"{db}.{re.escape(name)}$"
        variants = [(binaries[0], []), (binaries[1], []), (binaries[1], ["--fast"])]
        times = [[], [], []]
        paths = [None] * len(variants)
        for trial in range(4):
            for offset in range(3):
                i = (trial + offset) % 3
                binary, flags = variants[i]
                out = root / f"{label}-{i}"
                start = time.perf_counter()
                p = subprocess.run([binary, "-S", src, "-E", mode, "-M", pattern,
                                    "-C", "gzip", "-O", out, *flags], capture_output=True)
                duration = time.perf_counter() - start
                if p.returncode:
                    raise RuntimeError(f"binary {i} failed with code {p.returncode}")
                path, = out.glob("*.sql.gz")
                if trial:
                    times[i].append(duration)
                if trial < 3:
                    path.unlink()
                else:
                    paths[i] = path
        expected = digest(paths[0])
        for i, path in enumerate(paths):
            if i and digest(path) != expected:
                raise ValueError("Output mismatch")
            duration = statistics.median(times[i])
            print(label, ("baseline", "default", "fast")[i], f"{duration:.4f}s",
                  path.stat().st_size, "gzip bytes", f"{statistics.median(times[0])/duration:.2f}x", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("baseline", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = args.source.resolve()
        if src.suffix == ".zst":
            src = root / "dump.sql"
            with src.open("wb") as output:
                subprocess.run(["zstd", "-dc", "--", args.source], stdout=output, check=True)
        compare(root, src, [args.baseline.resolve(), Path(__file__).resolve().parents[1] / "mysqldumpsplitter"])
