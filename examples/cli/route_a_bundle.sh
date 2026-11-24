#!/usr/bin/env bash
# Resolve a bundle once, then route it several ways: your own standard, fewer
# candidates, no documents searched. Each variation reads the same saved resolution,
# which is why the two stages are separate commands.
#
# Needs the `metasource` command (`make setup`, then `source .venv/bin/activate`).
# No model, no key — so rank 1 on BM25 wins every field, and the last step shows
# `extract` refusing that routing.
#
#   examples/cli/route_a_bundle.sh                          # the sample deposit
#   examples/cli/route_a_bundle.sh path/to/bundle out/      # yours, saved to out/
set -euo pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd)"
bundle="${1:-$repo/data/quickstart/dataset}"
work="${2:-$(mktemp -d)}"
mkdir -p "$work"

echo_and_run() { printf '\n$ %s\n' "$*"; "$@"; }

# Resolve once. Everything below reads this file.
echo_and_run metasource resolve --bundle "$bundle" --out "$work/catalog.json" > /dev/null

# The default standard, with each field's working: candidates, type fit, verdict.
echo_and_run metasource route --catalog "$work/catalog.json" --debug \
    --out "$work/plan.yaml"

# Your own standard over the same catalog: a .yaml file, kept with your data
# (format in docs/guides/extending.md).
cat > "$work/my_standard.yaml" <<'YAML'
name: my_standard
fields:
  title:
    type: str
    required: true
    description: Title of the dataset
  temporal_coverage:
    description: The time period the data spans, from and to date
  variables:
    type: list[str]
    description: The names of the measured variables in the data
YAML
echo_and_run metasource route --catalog "$work/catalog.json" \
    --standard "$work/my_standard.yaml" --out "$work/my_standard_plan.yaml"

# A smaller recall budget, and no documents searched: the fields only prose could
# answer come back unanswered, which is the coverage line doing its job.
echo_and_run metasource route --catalog "$work/catalog.json" \
    --candidates 3 --search-doc none --out "$work/plan_without_documents.yaml"

# No judge decided these plans, so extraction refuses them rather than give every
# wrong pick a citation. examples/cli/extract_a_record.sh routes with judges.
if ! echo_and_run metasource extract --catalog "$work/catalog.json" \
    --plan "$work/plan.yaml" --out "$work/extracted.json"; then
    echo "Refused, as expected."
fi
echo "Plans saved in $work."
