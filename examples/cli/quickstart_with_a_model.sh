#!/usr/bin/env bash
# The quickstart's four commands, with a model: a folder in, a record out. Each reads the
# file the one before it saved. Shown in docs/get-started/quickstart.md, "The record: four
# commands", and in docs/guides/cli.md, steps 4 to 6.
#
# Run it from the repository's root, after `make setup` and `source .venv/bin/activate`:
#
#   examples/cli/quickstart_with_a_model.sh
#
# Needs a model: an endpoint in .env (LLM_ENDPOINT_<NAME>_URL), named with a model in
# settings/default.yaml. The last command asks public registries and OLS, over the
# network. Each command saves what it made in data/output.
set -euo pipefail
[ -d data/quickstart ] || { echo "Run it from the repository's root." >&2; exit 1; }
set -x

metasource resolve --bundle data/quickstart/dataset --llm \
                   --out data/output/catalog.json
metasource route --catalog data/output/catalog.json --schema quickstart \
                 --llm --llm-workers 8 --out data/output/plan.yaml
metasource extract --catalog data/output/catalog.json --plan data/output/plan.yaml \
                   --schema quickstart --llm \
                   --out data/output/extracted.json --record data/output/record.json
metasource external-lookup --extracted data/output/extracted.json --llm \
                   --out data/output/external_lookups.json --record data/output/record.json
