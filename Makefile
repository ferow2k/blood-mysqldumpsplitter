BLOOD ?= blood
PYTHON ?= python3

.PHONY: build deps check test clean

build: deps
	$(BLOOD) build --frozen --release -o mysqldumpsplitter

deps:
	$(BLOOD) pkg fetch

check: deps
	$(BLOOD) check --frozen
	$(BLOOD) lint --frozen

test: check build
	$(BLOOD) test --frozen
	$(PYTHON) -m unittest discover -s tests -v

clean:
	rm -f mysqldumpsplitter
