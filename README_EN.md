# Open Creator Studio

[![CI](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[简体中文](./README.md) · [`creator-dna/v1` Spec](./spec/creator-dna-v1/SPEC.md) · [Architecture Plan](./docs/MASTER_PLAN.md) · [Contributing](./CONTRIBUTING.md)

An open-source, **creator-first Skill suite for self-evolving video workflows**—no mandatory paid APIs, no platform crawlers, and a strict split between shareable style config and local private assets. Load it into Claude Code, Codex, Antigravity, Pi, or OpenCode, and drive **3 coaches + 6 production steps + 1 cross-stage QA reviewer (10 modules total)** from a single personal style profile.

- **Inner loop**: Everyday chat feedback and script edits distill into your style profile—separating one-off instructions from lasting habits—with instant rollback.
- **Outer loop**: Performance data you bring yourself reveals winning patterns that guide future topics, scripts, and editing rhythm.

## Architecture Overview

![Architecture Overview](docs/assets/architecture_en.svg)

## Start with a neutral profile

With Python 3.11+ on macOS or Linux, run these commands from the checkout root. Use a new target directory to inspect the defaults before enabling optional style rules.

```bash
./scripts/ocs profile_coach init --target ./my-profile --preset blank-neutral
./scripts/ocs profile_coach validate --profile ./my-profile
./scripts/ocs video_editing theme-tokens --profile ./my-profile
```

Validation should return `ok: true` and `errors: []`. You can also start with `tech-warm-paper` or `geek-dark-minimal`. After installation, use the host's `ocs` launcher from any project. See [installation, verification and switching styles](./docs/usage.md).

## 10-Skill Directory

| Module | Group | What It Does |
| --- | --- | --- |
| [Profile Coach](./skills/creator-profile-coach/SKILL.md) | Setup | Builds your style profile, extracts writing habits, packs shareable themes, and saves recurring chat edits with easy rollback. |
| [Clone Mentor](./skills/creator-clone-mentor/SKILL.md) | Setup | Provides recording checklists and domain cue cards, checks audio health automatically, and generates notebooks for compatible cloud training adapters. |
| [Growth Retro](./skills/creator-growth-retro/SKILL.md) | Retro | Reads performance stats or screenshot notes you supply, pinpoints five-step funnel bottlenecks, and updates public style insights safely. |
| [Topic Scout](./skills/creator-topic-scout/SKILL.md) | Production | Scores timely topic ideas against your channel history, penalizes repetition, and delivers clean title drafts with a clear brief. |
| [Script Style](./skills/creator-script-style/SKILL.md) | Production | Recalls how you naturally phrase ideas, trims stiff phrasing and stage cues, and checks every draft before handing it off. |
| [Voice Synthesis](./skills/creator-voice-tts/SKILL.md) | Production | Checks specialized names and pacing, repairs natural breath tails, and blends clips smoothly so narration sounds steady and human. |
| [Video Director](./skills/creator-video-director/SKILL.md) | Production | Turns your script into a styled treatment and shot plan, validates five core rules, and exports an offline storyboard for review. |
| [Digital Avatar](./skills/creator-digital-human/SKILL.md) | Production | Plans subtle, restrained avatar appearances, packages segment inputs, verifies render and lip-sync evidence, and prepares overlays. |
| [Video Editing](./skills/creator-video-editing/SKILL.md) | Production | Coordinates motion graphics, concise captions, and thumbnail clarity, with an optional second master without background music. |
| [QA Reviewer](./skills/creator-qa-reviewer/SKILL.md) | QA | Generates an author-specific rubric, flags style drift and audio-visual defects across every stage, and caps automatic repair rounds. |

## Tests and release checks

The [contributor guide](./CONTRIBUTING.md) covers the 15 stages in `./scripts/run_all_tests.sh`, including privacy and hardcoding checks, all 10 engines, end-to-end workflows, and validation and pack round trips for every community preset.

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
