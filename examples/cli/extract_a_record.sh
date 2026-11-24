#!/usr/bin/env bash
# Route with the judges, then extract the plan: every routed field read from the source
# its routing names. The passage reader reads a value stated in prose while routing; the
# arbiter settles the values code left in conflict.
#
# Needs the `metasource` command (`make setup`, then `source .venv/bin/activate`)
# and a model: an endpoint in .env (LLM_ENDPOINT_<NAME>_URL), named with a model in
# settings/default.yaml.
# The route and the extract below call it.
#
#   examples/cli/extract_a_record.sh                        # the sample deposit
#   examples/cli/extract_a_record.sh path/to/bundle out/    # yours, saved to out/
set -euo pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd)"
bundle="${1:-$repo/data/quickstart/dataset}"
work="${2:-$(mktemp -d)}"
mkdir -p "$work"

echo_and_run() { printf '\n$ %s\n' "$*"; "$@"; }

echo_and_run metasource resolve --bundle "$bundle" --out "$work/catalog.json" > /dev/null

# Judges decide what answers each field, or that nothing does, and read each value
# stated in prose; 8 calls at a time.
echo_and_run metasource route --catalog "$work/catalog.json" \
    --llm --llm-workers 8 --out "$work/plan.yaml"

# The arbiter on, and each field's working: every value its sources offered, and why
# the one in the record was taken. Two files: what the files say, with the evidence,
# and the record, each field's outcome.
echo_and_run metasource extract --catalog "$work/catalog.json" \
    --plan "$work/plan.yaml" --llm --debug \
    --out "$work/extracted.json" --record "$work/record.json"

echo "What the files say is in $work/extracted.json; the record, in $work/record.json."
