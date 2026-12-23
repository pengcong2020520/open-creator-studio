#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

echo "=== [1/12] Strict privacy, zero-media & zero-crawler release gate ==="
python3 scripts/privacy_release_gate.py --root . --strict --json

echo "=== [2/12] Root unit & E2E test suites ==="
python3 -m unittest discover -s tests -p "test_*.py" -v

echo "=== [3/12] creator-profile-coach ==="
./engines/profile_coach/coach.sh test

echo "=== [4/12] creator-clone-mentor ==="
./engines/clone_mentor/mentor.sh test

echo "=== [5/12] creator-growth-retro security-check ==="
./engines/growth_retro/retro.sh security-check

echo "=== [6/12] creator-growth-retro test ==="
./engines/growth_retro/retro.sh test

echo "=== [7/12] creator-topic-scout ==="
./engines/topic_scout/scout.sh test

echo "=== [8/12] creator-script-style ==="
./engines/script_style/script.sh test

echo "=== [9/12] creator-voice-tts ==="
./engines/voice_tts/voice.sh test

echo "=== [10/12] creator-video-director ==="
./engines/video_director/director.sh test

echo "=== [11/12] creator-digital-human ==="
./engines/digital_human/avatar.sh test

echo "=== [12/12] creator-video-editing ==="
./engines/video_editing/edit.sh test

echo "ALL_TESTS_AND_GATES_PASSED"
