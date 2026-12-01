#!/usr/bin/env bash
# Route the sample deposit's schema over its saved resolution, without a model: then
# with no documents searched, other ways it costs nothing to try, and each field's
# working. Shown in docs/guides/cli.md, "2. Route a schema over it" and "3. See each
# field's working".
#
# Run it from the repository's root, after `make setup` and `source .venv/bin/activate`:
#
#   examples/cli/route_a_schema.sh
#
# Each command saves what it made in data/output.
set -euo pipefail
[ -d data/quickstart ] || { echo "Run it from the repository's root." >&2; exit 1; }
set -x

metasource resolve --out data/output/catalog.json > /dev/null

metasource route --catalog data/output/catalog.json --out data/output/plan.yaml

metasource route --catalog data/output/catalog.json --search-doc none \
                 --out data/output/no_docs_plan.yaml

metasource route --catalog data/output/catalog.json --schema data/schemas/quickstart.yaml \
                 --out data/output/plan.yaml
metasource route --catalog data/output/catalog.json --candidates 3 \
                 --out data/output/three_candidates_plan.yaml
metasource route --catalog data/output/catalog.json --search-doc README.md \
                 --out data/output/readme_plan.yaml

metasource route --catalog data/output/catalog.json --debug --out data/output/plan.yaml

# No judge decided this plan, so extraction refuses it rather than give every wrong pick
# a citation. examples/cli/quickstart_with_a_model.sh routes with the judges.
if ! metasource extract --catalog data/output/catalog.json --plan data/output/plan.yaml \
                        --out data/output/extracted.json; then
    echo "Refused, as expected."
fi
