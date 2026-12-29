BLOOD ?= blood
PYTHON ?= python3

.PHONY: build check test clean

build:
	$(BLOOD) build --frozen --release -o mysqldumpsplitter

check:
	$(BLOOD) check --frozen
	$(BLOOD) lint --frozen

test: check build
	$(BLOOD) test --frozen
	$(PYTHON) -m unittest discover -s tests -v

clean:
	rm -f mysqldumpsplitter
