SHELL := /bin/sh

UV := uv
PYTHON-VERSION := 3.11

# Targets use `uv run --group <name>`, which adds a dependency group without removing
# the others; `uv sync` would remove every group it is not given.

.PHONY: help setup hooks uv-clean activate docs docs-rebuild docs-update docs-clean demo docker-install-demo docker-run-demo docker-build-docs docker-build docker-up docker-down docker-logs lint compile test eval ci ci-install secrets

help:
	@printf '%s\n' \
		'Development:' \
		'  make setup        - install everything for development: the package, the demo and docs groups' \
		'  make hooks        - install the commit hooks (secret scan and lint before each commit)' \
		'  make activate     - print the command to activate the virtual environment' \
		'  make uv-clean     - remove the virtual environment (the lock file is kept)' \
		'' \
		'Checks:' \
		'  make ci           - install what CI installs, then lint, compile and test, as GitHub does' \
		'  make lint         - run the ruff linter' \
		'  make compile      - byte-compile every Python file to catch syntax errors' \
		'  make test         - run the unit tests' \
		'  make secrets      - scan the whole git history for leaked credentials (needs gitleaks)' \
		'  make eval         - grade the router against the hand-made labels in eval/data' \
		'' \
		'Documentation:' \
		'  make docs         - build the documentation and open it in the browser' \
		'  make docs-rebuild - rebuild the documentation from scratch' \
		'  make docs-update  - rebuild the documentation on every change, served locally' \
		'  make docs-clean   - remove the built and generated documentation' \
		'' \
		'Demo app:' \
		'  make demo         - run the Streamlit app locally' \
		'  make docker-up    - build and start the app, Caddy and the login with Docker Compose' \
		'  make docker-down  - stop them' \
		'  make docker-logs  - follow their logs' \
		'  make docker-build - build the images without starting them'


# Development environment
setup:
	$(UV) python pin $(PYTHON-VERSION)
	$(UV) sync --all-groups

hooks:
	$(UV) tool install pre-commit
	$(UV) tool run pre-commit install

activate:
	@printf '%s\n' 'source .venv/bin/activate'

uv-clean:
	rm -rf .venv


# Documentation
docs:
	$(UV) run --group docs sphinx-build -b html docs docs/_build/html
	open docs/_build/html/index.html

docs-rebuild:
	$(UV) run --group docs sphinx-build -E -a -b html docs docs/_build/html
	open docs/_build/html/index.html

docs-update:  # sphinx-autobuild is fetched for the run, not locked in the docs group
	$(UV) run --group docs --with sphinx-autobuild sphinx-autobuild docs docs/_build/html

docs-clean:
	rm -rf docs/_build docs/reference/api docs/reference/cli.md docs/reference/prompts.md


# Demo app
demo:
	$(UV) run --group demo streamlit run demo_app.py


# Docker (the Dockerfile's stages call the docker-* install and run targets)
docker-install-demo:
	$(UV) sync --locked --no-default-groups --group demo

docker-run-demo:
	$(UV) run --no-sync --group demo streamlit run demo_app.py --server.address=0.0.0.0 --server.port=8501

docker-build-docs:
	$(UV) sync --locked --no-default-groups --group docs
	$(UV) run --no-sync sphinx-build -E -b html docs docs/_build/html

docker-build:
	docker compose build

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down

docker-logs:
	docker compose logs -f metadata-demo caddy authentik-server authentik-worker


# Checks
lint:
	$(UV) run ruff check .

compile:
	$(UV) run python -m compileall -q metasource demo eval examples tests demo_app.py

test:
	$(UV) run python -m unittest discover -s tests -p 'test*.py'

secrets:  # every commit, not only the working tree; --redact keeps secrets out of the output
	gitleaks git --redact -v .

eval:
	$(UV) run python -m eval score

ci-install:  # exactly what GitHub's CI installs; the app pages are tested too
	$(UV) sync --locked --no-default-groups --group demo --group dev

ci: ci-install lint compile test
