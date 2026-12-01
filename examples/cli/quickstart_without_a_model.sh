#!/usr/bin/env bash
# The quickstart without a model: what each column of the sample deposit means, then what
# answers each field of its schema. Shown in docs/get-started/quickstart.md, "Without
# a model".
#
# Run it from the repository's root, after `make setup` and `source .venv/bin/activate`:
#
#   examples/cli/quickstart_without_a_model.sh
#
# Each command saves what it made in data/output.
set -euo pipefail
[ -d data/quickstart ] || { echo "Run it from the repository's root." >&2; exit 1; }
set -x

# What does each column mean?
metasource resolve --bundle data/quickstart/dataset --out data/output/catalog.json
# What answers each field of the schema?
metasource route --catalog data/output/catalog.json --schema quickstart \
                 --out data/output/plan.yaml
