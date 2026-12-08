#!/usr/bin/env bash
# Manage isolated snes-sfx-demo git worktrees (wt-<worker>) for CannonBall X-GSU swarm workers.
# Automatically symlinks untracked compiled libSFX/tools binaries from snes-sfx-demo so both
# cannonball-sfx/Makefile and X-GSU/tests/*/Makefile build cleanly inside worktrees.
#
# Usage:
#   ./tools/cb-worktree.sh <worker>               # Create or show wt-<worker> on branch cb/<worker>
#   ./tools/cb-worktree.sh --sync-tools [worker]  # Symlink missing libSFX/tools bins into wt-* worktree(s)
#   ./tools/cb-worktree.sh --remove <worker>      # Remove wt-<worker> worktree
#   ./tools/cb-worktree.sh --list                 # List active snes-sfx-demo worktrees
set -euo pipefail

UMBRELLA_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SUBMODULE_DIR="${UMBRELLA_ROOT}/snes-sfx-demo"

# Untracked/gitignored compiled tool outputs under libSFX/tools/
LIBSFX_TOOL_LINKS=(
  "libSFX/tools/cc65/bin"
  "libSFX/tools/superfamicheck/bin"
  "libSFX/tools/superfamiconv/bin"
  "libSFX/tools/brrtools/bin"
  "libSFX/tools/lz4/programs/lz4"
)

usage() {
  cat <<'EOF'
Usage:
  ./tools/cb-worktree.sh <worker>               Create wt-<worker> on branch cb/<worker>
  ./tools/cb-worktree.sh --sync-tools [worker]  Symlink missing libSFX/tools bins into worktree(s)
  ./tools/cb-worktree.sh --remove <worker>      Remove wt-<worker> worktree
  ./tools/cb-worktree.sh --list                 List active snes-sfx-demo worktrees
EOF
}

validate_worker() {
  local worker="$1"
  if [[ ! "${worker}" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
    echo "Error: invalid worker name '${worker}' (expected [a-z0-9][a-z0-9_-]*)" >&2
    exit 1
  fi
}

sync_libsfx_tools() {
  local wt_path="$1"
  local linked=0
  for rel in "${LIBSFX_TOOL_LINKS[@]}"; do
    local src="${SUBMODULE_DIR}/${rel}"
    local dst="${wt_path}/${rel}"
    if [[ -e "${src}" && ! -e "${dst}" && ! -L "${dst}" ]]; then
      mkdir -p "$(dirname "${dst}")"
      ln -s "${src}" "${dst}"
      linked=$((linked + 1))
    fi
  done
  echo "Synced libSFX/tools into ${wt_path} (${linked} symlink(s) added)"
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
  --sync-tools)
    if [[ $# -eq 2 ]]; then
      validate_worker "$2"
      wt_path="${UMBRELLA_ROOT}/wt-$2"
      if [[ ! -d "${wt_path}" ]]; then
        echo "Error: worktree not found: ${wt_path}" >&2
        exit 1
      fi
      sync_libsfx_tools "${wt_path}"
    elif [[ $# -eq 1 ]]; then
      found=0
      for wt_path in "${UMBRELLA_ROOT}"/wt-*; do
        if [[ -d "${wt_path}/libSFX/tools" ]]; then
          sync_libsfx_tools "${wt_path}"
          found=1
        fi
      done
      if [[ ${found} -eq 0 ]]; then
        echo "No active wt-* worktrees found under ${UMBRELLA_ROOT}"
      fi
    else
      usage >&2
      exit 1
    fi
    exit 0
    ;;
  --remove)
    if [[ $# -ne 2 ]]; then
      usage >&2
      exit 1
    fi
    validate_worker "$2"
    wt_path="${UMBRELLA_ROOT}/wt-$2"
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
validate_worker "${worker}"

wt_path="${UMBRELLA_ROOT}/wt-${worker}"
branch="cb/${worker}"

if [[ -d "${wt_path}" ]]; then
  sync_libsfx_tools "${wt_path}"
  echo "Worktree already exists: ${wt_path} (branch: $(git -C "${wt_path}" rev-parse --abbrev-ref HEAD))"
  exit 0
fi

git -C "${SUBMODULE_DIR}" worktree add "${wt_path}" -B "${branch}"
sync_libsfx_tools "${wt_path}"
echo "Created worktree: ${wt_path} on branch ${branch}"
echo "Project path:     ${wt_path}/X-GSU/cannonball-sfx"
