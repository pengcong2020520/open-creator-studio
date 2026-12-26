#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SKILLS_SRC="${REPO_ROOT}/skills"

TARGET_DIR=""
AGENT=""
COPY_MODE=0
DRY_RUN=0
LIST_ONLY=0
REPLACE=0

usage() {
  cat <<'EOF'
Usage: scripts/install_skills.sh [options]

Install all 10 open-creator-studio Agent Skills and a project-relative ocs launcher.
Keep the checkout in place. From another directory, run <target>/ocs profile_coach --help.

Options:
  --target <dir>       Explicit target skills directory
  --agent <name>       Preset target: claude | codex | antigravity | agents
  --copy               Copy skill directories instead of symlinking
  --replace            Back up conflicting entries before replacing them
  --dry-run            Show actions without writing to disk
  --list               List all bundled skills and exit
  --help               Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      TARGET_DIR="${2:-}"
      shift 2
      ;;
    --agent)
      AGENT="${2:-}"
      shift 2
      ;;
    --copy)
      COPY_MODE=1
      shift
      ;;
    --replace)
      REPLACE=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --list)
      LIST_ONLY=1
      shift
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

mapfile_skills() {
  find "${SKILLS_SRC}" -mindepth 1 -maxdepth 1 -type d -name "creator-*" | sort
}

if [[ "${LIST_ONLY}" -eq 1 ]]; then
  echo "Bundled open-creator-studio skills:"
  while IFS= read -r d; do
    [[ -n "${d}" ]] || continue
    echo "  - $(basename "${d}")"
  done < <(mapfile_skills)
  exit 0
fi

if [[ -z "${TARGET_DIR}" && -n "${AGENT}" ]]; then
  case "${AGENT}" in
    claude)      TARGET_DIR="${HOME}/.claude/skills" ;;
    codex)       TARGET_DIR="${HOME}/.codex/skills" ;;
    antigravity) TARGET_DIR="${HOME}/.gemini/antigravity/skills" ;;
    agents)      TARGET_DIR="${HOME}/.agents/skills" ;;
    *)
      echo "Unsupported --agent value: ${AGENT} (use claude|codex|antigravity|agents)" >&2
      exit 1
      ;;
  esac
fi

if [[ -z "${TARGET_DIR}" ]]; then
  echo "Error: provide either --target <dir> or --agent <name> (or use --list)." >&2
  exit 1
fi

exec python3 -B "${SCRIPT_DIR}/install_skills.py" "${SKILLS_SRC}" "${TARGET_DIR}" "${COPY_MODE}" "${DRY_RUN}" "${REPLACE}"
