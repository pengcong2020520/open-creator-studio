#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

echo "=== [1/15] Strict privacy, zero-media & zero-crawler release gate ==="
python3 scripts/privacy_release_gate.py --root . --strict --json

echo "=== [2/15] Permanent anti-hardcoding CI gate ==="
python3 scripts/check_no_hardcoding.py --root . --json

echo "=== [3/15] Root unit & E2E test suites ==="
python3 -m unittest discover -s tests -p "test_*.py" -v

echo "=== [4/15] creator-profile-coach ==="
./engines/profile_coach/coach.sh test

echo "=== [5/15] creator-clone-mentor ==="
./engines/clone_mentor/mentor.sh test

echo "=== [6/15] creator-growth-retro security-check ==="
./engines/growth_retro/retro.sh security-check

echo "=== [7/15] creator-growth-retro test ==="
./engines/growth_retro/retro.sh test

echo "=== [8/15] creator-topic-scout ==="
./engines/topic_scout/scout.sh test

echo "=== [9/15] creator-script-style ==="
./engines/script_style/script.sh test

echo "=== [10/15] creator-voice-tts ==="
./engines/voice_tts/voice.sh test

echo "=== [11/15] creator-video-director ==="
./engines/video_director/director.sh test

echo "=== [12/15] creator-digital-human ==="
./engines/digital_human/avatar.sh test

echo "=== [13/15] creator-video-editing ==="
./engines/video_editing/edit.sh test

echo "=== [14/15] creator-qa-reviewer ==="
./engines/qa_reviewer/review.sh test

echo "=== [15/15] Validate all community presets (including blank-neutral) ==="
./engines/profile_coach/coach.sh validate --profile ./community-profiles/blank-neutral
./engines/profile_coach/coach.sh validate --profile ./community-profiles/tech-warm-paper
./engines/profile_coach/coach.sh validate --profile ./community-profiles/geek-dark-minimal

echo "ALL_TESTS_AND_GATES_PASSED"
