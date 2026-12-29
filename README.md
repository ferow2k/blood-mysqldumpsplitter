# MySQL Dump Splitter for Blood

List databases and tables or extract selected sections from a `mysqldump` file.
The CLI scans the input once, even when writing hundreds of tables. It streams
large `INSERT` statements without loading the entire statement into memory.

This is a standalone [Blood](https://blood-lang.org/) port of
[Kedar M Vaijanapurkar's MySQLDumpSplitter](https://github.com/kedarvj/mysqldumpsplitter).

## Comparison with the original MySQLDumpSplitter

For `ALLTABLES`, the original Bash script lists tables and then scans the
dump again for each table. The Blood port routes each section to its output
as it reads the dump. For gzip input, that also means decompressing it only once.

| Task | Tables in dump | Original Bash | Blood | Speedup |
| --- | ---: | ---: | ---: | ---: |
| List tables | 32 | 130.95 ms | 6.47 ms | 20.2× |
| Extract the last table | 32 | 69.72 ms | 7.48 ms | 9.3× |
| Extract all tables | 4 | 298.59 ms | 23.60 ms | 12.7× |
| Extract all tables | 32 | 895.17 ms | 41.86 ms | 21.4× |
| Extract the last table, gzip | 8 | 164.32 ms | 50.49 ms | 3.3× |
| Extract all tables, gzip | 8 | 1,154.30 ms | 106.39 ms | 10.9× |

Measured on an Apple M1 Pro running macOS 27.3.1 with ~16 MiB synthetic
dumps, [upstream `6abb69c`](https://github.com/kedarvj/mysqldumpsplitter/tree/6abb69cf85cf19dc1ec45c2d0106fa16d495c0e7)
and a Blood 0.0.26 release build. Times are medians of three runs after a
warmup. Gzip rows use compressed input and output without `--fast`; other
rows use plain SQL. These are end-to-end CLI timings, including process
startup. Results vary with table count, data and hardware.
[Reproduce the comparison](benchmarks/README.md#synthetic-comparison).

### Switching from Bash

The main extraction flags carry over, but output and configuration differ:

| Behavior | Original Bash | Blood |
| --- | --- | --- |
| Dump header | Copies the first 17 lines and adds a banner | Copies the preamble up to the first marker |
| Section boundary | Includes the next section's marker | Stops before the next marker |
| Existing output | Can overwrite a file | Stops rather than replacing it |
| Configuration | Sources a shell file | Reads literal `KEY=value` settings |
| Gzip | Runs an external command | Uses zlib and parallel libdeflate compression |

## Install a release

Download the archive for Apple Silicon (`macos-arm64`) or x86-64 Linux
(`linux-x86_64`) and `SHA256SUMS` from [GitHub Releases](https://github.com/ferow2k/blood-mysqldumpsplitter/releases).
The binaries require zlib and libdeflate, but not the Blood compiler.
On macOS install `brew install libdeflate`; on Ubuntu 24.04 use
`sudo apt install libdeflate0 zlib1g`.

```sh
archive=mysqldumpsplitter-macos-arm64.tar.gz  # or mysqldumpsplitter-linux-x86_64.tar.gz
grep -F "  $archive" SHA256SUMS | shasum -a 256 -c -
mkdir -p splitter
tar -xzf "$archive" -C splitter
./splitter/mysqldumpsplitter --help
```

## Build from source

Install [Blood 0.0.26](https://github.com/anomalyco/blood/releases/tag/v0.0.26)
and put `blood` on your `PATH`. You also need Make, Clang, zlib and libdeflate.

```sh
# macOS (Apple Silicon, Xcode Command Line Tools)
brew install libdeflate

# Or Ubuntu 24.04
sudo apt install make clang libdeflate-dev zlib1g-dev
```

From the repository root:

```sh
make
./mysqldumpsplitter --help
```

The executable links to the installed libdeflate library. To use a compiler
outside `PATH`, pass `BLOOD=/path/to/blood` to Make.

## Examples

```sh
# Inspect a compressed backup
./mysqldumpsplitter -S backup.sql.gz --desc

# Write out/orders.sql.gz
./mysqldumpsplitter -S backup.sql.gz -E TABLE -M orders

# Extract two tables from a specific database as plain SQL
./mysqldumpsplitter -S backup.sql -E DBTABLE -M 'shop.(orders|items)$' -C none -O shop

# Split a stream into databases, favoring speed over gzip size
mysqldump --all-databases | ./mysqldumpsplitter -S - -E ALLDBS --fast -O databases
```

### Selection

Use `--desc` for a listing, or `-E` / `--extract` with one of these modes:

| Mode | `-M` / `--match_str` | Result |
| --- | --- | --- |
| `DB` | `shop` | First database named `shop` |
| `TABLE` | `orders` | First table named `orders` |
| `ALLDBS` | — | One file per database |
| `ALLTABLES` | — | One file per table |
| `REGEXP` | `'log_'` | Tables whose names start with `log_` |
| `DBTABLE` | `'shop.*'` | All tables in `shop` |

`DBTABLE` (alias `DBTABLES`) splits the database name and table expression
at the first dot. Regex matches start at the beginning of the table name;
use `$` for an exact ending. `DB` and `TABLE` stop at the next applicable
marker, so they do not validate the unread remainder of the dump.

### Files and compression

- `-S`, `--source`: input file or `-` for stdin. `-D`, `--decompression`
  defaults to gzip for `.gz`, bzip2 for `.bz2`, xz for `.xz`, otherwise plain
  SQL. For compressed stdin, specify the codec explicitly.
- `-O`, `--output_dir`: output directory (default `out`). Existing files are
  never replaced. If different databases share a table name, use `DBTABLE`
  with a separate directory for each database.
- `-C`, `--compression`: `gzip` (default), `none`, `pigz`, `bzip2`, `xz`
  or `pxz`. The same choices apply to input. Codecs other than gzip and
  `none` require their executable on `PATH`.
- `--fast`: use gzip level 1 instead of 6. Parallel compression produces
  concatenated gzip members. Use a reader that supports all members, such
  as `gzip -dc`.
- `--config FILE`: read literal `KEY=value` lines. Supported keys are
  `SOURCE`, `EXTRACT`, `MATCH_STR`, `OUTPUT_DIR`, `COMPRESSION` and
  `DECOMPRESSION`. Surrounding quotes and full-line `#` comments are allowed.
  Later options override earlier ones.

### Dump format and failures

Keep `mysqldump` comments enabled. The splitter recognizes standard
`` -- Current Database: `name` `` and `` -- Table structure for table `name` ``
lines with UTF-8 names. Database selection requires database markers.
Extraction copies the preamble (up to 1 MiB) into each output. This is a
marker-based splitter, so it does not resolve SQL dependencies or guarantee
that a section can be restored independently.

Each completed file is published using a hard link in the output directory.
The filesystem must support hard links. If a later section fails, completed
files remain. Errors and unmatched selections exit with status 2.

## Development

Run `make test` with Python 3 installed to check, lint, build and run the
Blood and CLI tests. See [benchmarks](benchmarks/README.md) to compare builds.

| Path | Responsibility |
| --- | --- |
| `src/main.blood` | Entry point, native interface and exit status |
| `src/cli.blood` | Arguments, configuration and validation |
| `src/split.blood` | Marker detection, section selection and streaming |
| `native/streams.c` | POSIX I/O, decompression, subprocesses and publication |
| `native/gzip.c` | Ordered parallel gzip output using up to eight 512 KiB blocks |
| `tests/` | End-to-end tests using generated dumps |

## Publishing a release

After committing the version bump in `package.blood`, push a matching
`vMAJOR.MINOR.PATCH` tag on that commit. For example:

```sh
git tag -a v0.1.0 -m "Release v0.1.0"
git push origin v0.1.0
```

GitHub Actions publishes a release with generated notes, both tested archives
and `SHA256SUMS` only after both platform jobs succeed. Branch pushes and
pull requests do not publish releases.

## License

[MIT](LICENSE). Based on the [original Bash implementation](https://github.com/kedarvj/mysqldumpsplitter/tree/6abb69cf85cf19dc1ec45c2d0106fa16d495c0e7).
