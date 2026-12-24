#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

echo "=== [1/13] Strict privacy, zero-media & zero-crawler release gate ==="
python3 scripts/privacy_release_gate.py --root . --strict --json

echo "=== [2/13] Root unit & E2E test suites ==="
python3 -m unittest discover -s tests -p "test_*.py" -v

echo "=== [3/13] creator-profile-coach ==="
./engines/profile_coach/coach.sh test

echo "=== [4/13] creator-clone-mentor ==="
./engines/clone_mentor/mentor.sh test

echo "=== [5/13] creator-growth-retro security-check ==="
./engines/growth_retro/retro.sh security-check

echo "=== [6/13] creator-growth-retro test ==="
./engines/growth_retro/retro.sh test

echo "=== [7/13] creator-topic-scout ==="
./engines/topic_scout/scout.sh test

echo "=== [8/13] creator-script-style ==="
./engines/script_style/script.sh test

echo "=== [9/13] creator-voice-tts ==="
./engines/voice_tts/voice.sh test

echo "=== [10/13] creator-video-director ==="
./engines/video_director/director.sh test

echo "=== [11/13] creator-digital-human ==="
./engines/digital_human/avatar.sh test

echo "=== [12/13] creator-video-editing ==="
./engines/video_editing/edit.sh test

echo "=== [13/13] creator-qa-reviewer ==="
./engines/qa_reviewer/review.sh test

echo "ALL_TESTS_AND_GATES_PASSED"
