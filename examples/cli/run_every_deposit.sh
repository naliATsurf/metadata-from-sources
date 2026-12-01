#!/usr/bin/env bash
# The whole path on every deposit in a folder, one after another, every result kept in
# one batch folder; run again, a batch that stopped goes on with the deposits it had not
# finished. data/quickstart is such a folder, holding one deposit. Shown in
# docs/guides/cli.md, "7. Run every deposit in a folder", and docs/guides/batch.md,
# "Run it".
#
# Run it from the repository's root, after `make setup` and `source .venv/bin/activate`:
#
#   examples/cli/run_every_deposit.sh
#
# Needs a model: an endpoint in .env (LLM_ENDPOINT_<NAME>_URL), named with a model in
# settings/default.yaml. The `batch` profile calls it at every stage, and asks the public
# registries and OLS, over the network. The batch's folder is made in data/batch_results.
set -euo pipefail
[ -d data/quickstart ] || { echo "Run it from the repository's root." >&2; exit 1; }
set -x

metasource batch --deposits data/quickstart --schema quickstart --settings batch
