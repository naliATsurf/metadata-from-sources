#!/usr/bin/env bash
# What each column of the sample deposit means, with every source, then with one taken
# away, which is how you find out what each was carrying; then saved for routing. Shown
# in docs/guides/cli.md, "1. Describe the columns".
#
# Run it from the repository's root, after `make setup` and `source .venv/bin/activate`:
#
#   examples/cli/describe_the_columns.sh
set -euo pipefail
[ -d data/quickstart ] || { echo "Run it from the repository's root." >&2; exit 1; }
set -x

metasource resolve

metasource resolve --dictionary none         # no codebooks: 3/16 resolved, from the README
metasource resolve --doc none                # no documents: the codebook alone

metasource resolve --out data/output/catalog.json
