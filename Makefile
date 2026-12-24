# Shortcuts. Everything here can also be run by hand, see README.md.
.PHONY: setup run

# Installs the packages from the lock files and builds the interface. Run it again after getting new code.
setup:
	@if command -v uv >/dev/null 2>&1; then \
	  { [ -x .venv/bin/python ] || uv venv --python 3.12; } && uv pip sync --require-hashes requirements.lock; \
	else \
	  { .venv/bin/python -m pip --version >/dev/null 2>&1 || python3.12 -m venv --clear .venv; } && .venv/bin/python -m pip install --require-hashes -r requirements.lock; \
	fi
	cd frontend && npm ci && npm run build

# Options go in ARGS, for example: make run ARGS="--demo"
run:
	@exec ./workbench $(ARGS)
