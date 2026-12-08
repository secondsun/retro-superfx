#!/usr/bin/env bash
# Manage isolated snes-sfx-demo git worktrees (wt-<worker>) for CannonBall X-GSU swarm workers.
# Usage:
#   ./tools/cb-worktree.sh <worker>            # Create or show wt-<worker> on branch cb/<worker>
#   ./tools/cb-worktree.sh --remove <worker>   # Remove wt-<worker> worktree
#   ./tools/cb-worktree.sh --list              # List active snes-sfx-demo worktrees
set -euo pipefail

UMBRELLA_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SUBMODULE_DIR="${UMBRELLA_ROOT}/snes-sfx-demo"

usage() {
  cat <<'EOF'
Usage:
  ./tools/cb-worktree.sh <worker>            Create wt-<worker> on branch cb/<worker>
  ./tools/cb-worktree.sh --remove <worker>   Remove wt-<worker> worktree
  ./tools/cb-worktree.sh --list              List active snes-sfx-demo worktrees
EOF
}

if [[ $# -lt 1 ]]; then
  usage >&2
  exit 1
fi

case "$1" in
  -h|--help)
    usage
    exit 0
    ;;
  --list)
    git -C "${SUBMODULE_DIR}" worktree list
    exit 0
    ;;
  --remove)
    if [[ $# -ne 2 ]]; then
      usage >&2
      exit 1
    fi
    worker="$2"
    if [[ ! "${worker}" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
      echo "Error: invalid worker name '${worker}' (expected [a-z0-9][a-z0-9_-]*)" >&2
      exit 1
    fi
    wt_path="${UMBRELLA_ROOT}/wt-${worker}"
    git -C "${SUBMODULE_DIR}" worktree remove "${wt_path}"
    echo "Removed worktree: ${wt_path}"
    exit 0
    ;;
esac

if [[ $# -ne 1 ]]; then
  usage >&2
  exit 1
fi

worker="$1"
if [[ ! "${worker}" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  echo "Error: invalid worker name '${worker}' (expected [a-z0-9][a-z0-9_-]*)" >&2
  exit 1
fi

wt_path="${UMBRELLA_ROOT}/wt-${worker}"
branch="cb/${worker}"

if [[ -d "${wt_path}" ]]; then
  echo "Worktree already exists: ${wt_path} (branch: $(git -C "${wt_path}" rev-parse --abbrev-ref HEAD))"
  exit 0
fi

git -C "${SUBMODULE_DIR}" worktree add "${wt_path}" -B "${branch}"
echo "Created worktree: ${wt_path} on branch ${branch}"
echo "Project path:     ${wt_path}/X-GSU/cannonball-sfx"
