#!/usr/bin/env bash
# A folder in, a record out: resolve, route, extract and look up, with every
# model-backed role on, each stage reading the file the one before it saved. The recipe
# for running the pipeline on your own data.
#
# Needs the `metasource` command (`make setup`, then `source .venv/bin/activate`)
# and a model: an endpoint in .env (LLM_ENDPOINT_<NAME>_URL), named with a model in
# settings/default.yaml. The last step asks public registries and OLS, over the network.
#
#   examples/cli/whole_path.sh                                    # the sample deposit
#   examples/cli/whole_path.sh path/to/bundle my_standard.yaml out/
set -euo pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd)"
bundle="${1:-$repo/data/quickstart/dataset}"
standard="${2:-quickstart}"
work="${3:-$(mktemp -d)}"
mkdir -p "$work"

echo_and_run() { printf '\n$ %s\n' "$*"; "$@"; }

# 1. Describe the columns. The prose reader reads the narrative no codebook covers,
#    and only for the columns nothing else resolved.
echo_and_run metasource resolve --bundle "$bundle" --llm \
    --out "$work/catalog.json"

# 2. Route the standard's fields, and read each value stated in prose. The judges'
#    most useful answer is "none".
echo_and_run metasource route --catalog "$work/catalog.json" --standard "$standard" \
    --llm --llm-workers 8 --out "$work/plan.yaml"

# 3. Read each field from the sources its routing names, and let the arbiter settle the
#    values code left in conflict. The same --standard as step 2: a plan routed for
#    another standard is refused.
echo_and_run metasource extract --catalog "$work/catalog.json" --standard "$standard" \
    --plan "$work/plan.yaml" --llm \
    --out "$work/extracted.json" --record "$work/record.json"

# 4. Ask the public registries the standard names about the record, and link values to
#    ontology terms; the term chooser names a term when none is written as the value.
#    It writes the record again, with what the registries added.
echo_and_run metasource external-lookup --extracted "$work/extracted.json" --llm \
    --out "$work/external_lookups.json" --record "$work/record.json"

echo "
$work/catalog.json            the described columns
$work/plan.yaml               where each field is answered
$work/extracted.json          what the files say, every value with its evidence
$work/external_lookups.json   what the registries said
$work/record.json             the final record: each field's outcome"
