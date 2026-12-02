#!/usr/bin/env bash
# Clone assistant-ui/coding-agent-evals at the pinned commit and apply our patches.
# Usage: scripts/setup_upstream.sh [DEST]   (default: work/upstream)
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest="${1:-$here/work/upstream}"
repo="$(sed -n 's/^repo=//p' "$here/upstream.lock")"
commit="$(sed -n 's/^commit=//p' "$here/upstream.lock")"
if [[ ! -d "$dest/.git" ]]; then
  git clone --quiet "$repo" "$dest"
fi
cd "$dest"
git checkout --quiet "$commit"
git checkout --quiet -B evaltrust
git -c user.name=evaltrust -c user.email=evaltrust@localhost am --quiet "$here"/patches/*.patch
echo "upstream at $commit + $(ls "$here"/patches/*.patch | wc -l | tr -d ' ') patches -> $dest"
