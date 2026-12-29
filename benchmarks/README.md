# Benchmarks

Run `make` from the repository root first. Both scripts use the Python 3
standard library and report median wall time over three runs after a warmup.
They rotate the execution order and write to temporary directories.

## Synthetic comparison

Supply a local copy of the [upstream Bash script](https://github.com/kedarvj/mysqldumpsplitter/blob/6abb69cf85cf19dc1ec45c2d0106fa16d495c0e7/mysqldumpsplitter.sh).
Optionally pass a previous Blood binary as the second argument.

```sh
git clone https://github.com/kedarvj/mysqldumpsplitter.git ../mysqldumpsplitter-upstream
git -C ../mysqldumpsplitter-upstream checkout --detach 6abb69cf85cf19dc1ec45c2d0106fa16d495c0e7
python3 benchmarks/benchmark.py ../mysqldumpsplitter-upstream/mysqldumpsplitter.sh
```

The fixtures contain about 16 MiB of SQL split across 4, 8 or 32 tables.
The script checks listings and extracted table bodies, allowing for the
original script's banner and trailing marker. Single-table tests target the
last table to require a full scan. Gzip tests compress both input and output
and use the default level, not `--fast`. The comparison requires Bash and gzip.

## Local dump comparison

```sh
python3 benchmarks/benchmark_dump.py /path/to/backup.sql /path/to/previous-binary
```

This compares the previous binary with the current default and `--fast`
on the first and largest tables. It checks the final decompressed outputs
against the previous binary and reports compressed sizes. The source is
scanned before timing to select tables, so these are warm-cache measurements.

For `.sql.zst` input, install `zstd`. Expansion happens before timing.
Allow temporary space for the expanded dump and all three sets of gzip outputs.
