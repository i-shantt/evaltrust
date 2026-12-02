#!/usr/bin/env bash
# Clone assistant-ui/coding-agent-evals at the pinned commit and apply our patches.
# Usage: scripts/setup_upstream.sh [DEST] [LAST]
#   DEST defaults to work/upstream; LAST (e.g. 0004) stops after that patch number.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest="${1:-$here/work/upstream}"
last="${2:-9999}"
repo="$(sed -n 's/^repo=//p' "$here/upstream.lock")"
commit="$(sed -n 's/^commit=//p' "$here/upstream.lock")"
if [[ ! -d "$dest/.git" ]]; then
  git clone --quiet "$repo" "$dest"
fi
patches=()
for p in "$here"/patches/*.patch; do
  n="$(basename "$p" | cut -c1-4)"
  if (( 10#$n <= 10#$last )); then patches+=("$p"); fi
done
cd "$dest"
git checkout --quiet "$commit"
git checkout --quiet -B evaltrust
git -c user.name=evaltrust -c user.email=evaltrust@localhost am --quiet "${patches[@]}"
echo "upstream at $commit + ${#patches[@]} patches -> $dest"
