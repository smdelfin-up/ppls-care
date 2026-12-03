# PPLS-CARE monorepo — stub targets (fleshed out in later phases)
.PHONY: install test lint qa-test up-local

install:
	@echo "install: (stub) install workspace dependencies"

test:
	python -m pytest

qa-test:
	python -m pytest tests/qa -v

lint:
	ruff check .

up-local:
	@echo "up-local: (stub) start local stack"
