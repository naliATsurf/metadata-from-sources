#!/usr/bin/env bash
# Describe a bundle's columns, then take its sources away one at a time to see what
# each was carrying. Ends by saving the resolution, which is what `route` reads.
#
# Needs the `metasource` command (`make setup`, then `source .venv/bin/activate`).
# No model, no key.
#
#   examples/cli/resolve_a_bundle.sh                        # the test bundle
#   examples/cli/resolve_a_bundle.sh path/to/bundle out/    # yours, saved to out/
set -euo pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd)"
bundle="${1:-$repo/data/quickstart/dataset}"
work="${2:-$(mktemp -d)}"
mkdir -p "$work"

echo_and_run() { printf '\n$ %s\n' "$*"; "$@"; }

# Everything the bundle holds: its tables, codebooks and documents.
echo_and_run metasource resolve --bundle "$bundle"

# Without the codebook, only what the documents and the values say is left.
echo_and_run metasource resolve --bundle "$bundle" --dictionary none

# Without the documents, the codebook alone.
echo_and_run metasource resolve --bundle "$bundle" --doc none

# Save it, so routing never resolves again.
echo_and_run metasource resolve --bundle "$bundle" --out "$work/catalog.json" > /dev/null
echo "Saved $work/catalog.json — route it with examples/cli/route_a_bundle.sh."
