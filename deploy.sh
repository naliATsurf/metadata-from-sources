#!/bin/sh
# Deploy the demo on a server: clone the repository (or update the clone), then build
# and start it with Docker Compose. See docs/deployment/setup.md for .env and the sample data.
#
#   sh deploy.sh            # deploys main
#   sh deploy.sh <branch>   # deploys another branch
set -e

BRANCH=${1:-main}
REPO_URL=${REPO_URL:-https://github.com/naliATsurf/metadata-from-sources.git}
DIR=metadata-from-sources

if [ -d "$DIR" ]; then
  git -C "$DIR" fetch origin "$BRANCH"
  git -C "$DIR" checkout "$BRANCH"
  git -C "$DIR" pull --ff-only origin "$BRANCH"
else
  git clone --single-branch --branch "$BRANCH" "$REPO_URL" "$DIR"
fi

cd "$DIR"
sudo docker compose up -d --build
