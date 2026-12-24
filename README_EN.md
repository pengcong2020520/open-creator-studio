# Open Creator Studio

[![CI](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[简体中文](./README.md) · [`creator-dna/v1` Spec](./spec/creator-dna-v1/SPEC.md) · [Architecture Plan](./docs/MASTER_PLAN.md) · [Contributing](./CONTRIBUTING.md)

An open-source, **creator-first Skill suite for self-evolving video workflows**—no mandatory paid APIs, no platform crawlers, and a strict split between shareable style config and local private assets. Load it into Claude Code, Codex, Antigravity, Pi, or OpenCode, and drive **3 coaches + 6 production steps + 1 cross-stage QA reviewer (10 modules total)** from a single personal style profile.

- **Inner loop**: Everyday chat feedback and script edits distill into your style profile—separating one-off instructions from lasting habits—with instant rollback.
- **Outer loop**: Performance data you bring yourself reveals winning patterns that guide future topics, scripts, and editing rhythm.

## Architecture Overview

![Architecture Overview](docs/assets/architecture_en.svg)

## 10-Skill Directory

| Module | Group | What It Does |
| --- | --- | --- |
| [Profile Coach](./skills/creator-profile-coach/SKILL.md) | Setup | Builds your style profile, extracts writing habits, packs shareable themes, and saves recurring chat edits with easy rollback. |
| [Clone Mentor](./skills/creator-clone-mentor/SKILL.md) | Setup | Provides recording checklists and domain cue cards, checks audio health automatically, and prepares ready-to-run cloud training packs. |
| [Growth Retro](./skills/creator-growth-retro/SKILL.md) | Retro | Reads performance stats or screenshot notes you supply, pinpoints five-step funnel bottlenecks, and updates public style insights safely. |
| [Topic Scout](./skills/creator-topic-scout/SKILL.md) | Production | Scores timely topic ideas against your channel history, penalizes repetition, and delivers clean title drafts with a clear brief. |
| [Script Style](./skills/creator-script-style/SKILL.md) | Production | Recalls how you naturally phrase ideas, trims stiff phrasing and stage cues, and checks every draft before handing it off. |
| [Voice Synthesis](./skills/creator-voice-tts/SKILL.md) | Production | Checks specialized names and pacing, repairs natural breath tails, and blends clips smoothly so narration sounds steady and human. |
| [Video Director](./skills/creator-video-director/SKILL.md) | Production | Turns your script into a styled treatment and shot plan, validates five core rules, and exports an offline storyboard for review. |
| [Digital Avatar](./skills/creator-digital-human/SKILL.md) | Production | Plans subtle, restrained avatar appearances, packages single-chunk renders, checks lip-sync quality, and prepares clean overlays. |
| [Video Editing](./skills/creator-video-editing/SKILL.md) | Production | Coordinates motion graphics, concise captions, and thumbnail clarity, delivering matching scored and voice-only final masters. |
| [QA Reviewer](./skills/creator-qa-reviewer/SKILL.md) | QA | Generates an author-specific rubric, flags style drift and audio-visual defects across every stage, and caps automatic repair rounds. |

<details>
<summary>Developer reference: Skill IDs &amp; CLI entrypoints</summary>

| Module | Skill ID | CLI Entrypoint |
| --- | --- | --- |
| Profile Coach | `creator-profile-coach` | `./engines/profile_coach/coach.sh` |
| Clone Mentor | `creator-clone-mentor` | `./engines/clone_mentor/mentor.sh` |
| Growth Retro | `creator-growth-retro` | `./engines/growth_retro/retro.sh` |
| Topic Scout | `creator-topic-scout` | `./engines/topic_scout/scout.sh` |
| Script Style | `creator-script-style` | `./engines/script_style/script.sh` |
| Voice Synthesis | `creator-voice-tts` | `./engines/voice_tts/voice.sh` |
| Video Director | `creator-video-director` | `./engines/video_director/director.sh` |
| Digital Avatar | `creator-digital-human` | `./engines/digital_human/avatar.sh` |
| Video Editing | `creator-video-editing` | `./engines/video_editing/edit.sh` |
| QA Reviewer | `creator-qa-reviewer` | `./engines/qa_reviewer/review.sh` |

</details>

## Switch Community Style Packs in One Command

Two anonymized public packs are included out of the box: `tech-warm-paper` (warm paper + warm orange + restrained avatar) and `geek-dark-minimal` (dark charcoal + tech blue + no avatar). Importing a public pack updates visual and editing preferences while keeping your local `private/` folder untouched:

```bash
# Initialize your creator profile
./engines/profile_coach/coach.sh init --target ./my-profile --preset tech-warm-paper

# Export and switch to geek-dark-minimal while preserving ./my-profile/private/
./engines/profile_coach/coach.sh export-pack --profile community-profiles/geek-dark-minimal --out /tmp/geek-dark.zip
./engines/profile_coach/coach.sh import-pack --pack /tmp/geek-dark.zip --target ./my-profile

# Inspect the updated theme tokens and avatar policy
./engines/video_editing/edit.sh theme-tokens --profile ./my-profile
```

## Quick Install into Host Agents

```bash
# List all 10 bundled skills
./scripts/install_skills.sh --list

# Symlink into your host Agent (claude | codex | antigravity | agents)
./scripts/install_skills.sh --agent claude

# Or preview installation to a custom directory
./scripts/install_skills.sh --target /path/to/skills --dry-run
```

## Run Full Tests & Release Gate

```bash
./scripts/run_all_tests.sh
```

This runs:
1. Privacy & zero-crawler gate: `python3 scripts/privacy_release_gate.py --root . --strict --json`
2. All root unit and 10-Skill end-to-end integration tests
3. All 10 individual engine test suites plus security checks (13 stages total)

## Acknowledgments & References

This project builds on ideas, specifications, and local media tooling from the following open-source projects and public creator methodologies:

- [`video-shotcraft`](https://github.com/Vincentwei1021/video-shotcraft) (Shot recipe cards & gallery: [`library.html`](https://vincentwei1021.github.io/video-shotcraft/library.html))
- [`HyperFrames`](https://github.com/heygen-com/hyperframes)
- [`herk-edit-kit`](https://github.com/nateherkai/herk-edit-kit)
- [`Remotion`](https://github.com/remotion-dev/remotion)
- [`Agent Skills`](https://github.com/agentskills/agentskills)
- [`AIHOT`](https://aihot.news)
- [`Qwen3-TTS`](https://github.com/QwenLM/Qwen3-TTS)
- [`MuseTalk 1.5`](https://github.com/TMElyralab/MuseTalk)
- [`InfiniteTalk`](https://github.com/MeiGen-AI/InfiniteTalk)
- [`FunASR`](https://github.com/modelscope/FunASR)

We also thank the open-source community and knowledge-creator channels whose public storytelling structure, pacing, and visual craft inspired parts of this workflow. Zero private or restricted data is included in this repository.

## License

[MIT License](./LICENSE)
