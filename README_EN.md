# Open Creator Studio

[![CI](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[简体中文](./README.md) · [`creator-dna/v1` Spec](./spec/creator-dna-v1/SPEC.md) · [Baseline `MASTER_PLAN.md`](./docs/MASTER_PLAN.md) · [Phase 1 Review](./docs/reviews/phase_1_review.md) · [Contributing](./CONTRIBUTING.md)

An open-source, **host-Agent-native, public/private-layered, zero-external-API-key, zero-crawler** Skill suite for self-evolving video creators. Load it into Claude Code, Codex, Antigravity, or OpenCode and drive **3 cold-start & growth coaches + 6 production pipelines + 1 cross-stage DNA QA reviewer (10 skills total)** powered by a **dual-engine self-evolution flywheel**: the **outer loop** (`creator-growth-retro`) extracts `viral_genes` from online performance data, while the **inner loop** (`creator-profile-coach`) distills recurring human-AI chat corrections (strictly separating `one_off` vs `recurring`, with atomic snapshot rollback) into your DNA and local RAG corpus.

## Architecture Overview

```text
                ┌──────────────────────────────────────────────────────────┐
                │            creator-dna/v1 Open Style Profile             │
                │  public/ (shareable, exportable, PR-exchangeable)        │
                │    profile / style_dna / brand_visual / edit_grammar /   │
                │    channel_dna / voice_lexicon / growth_roadmap.md       │
                │  private/ (local only, gitignored)                       │
                │    corpus / voice / avatar / analytics                   │
                └───────────────────────────┬──────────────────────────────┘
                                            │
         ┌──────────────────────────────────┴──────────────────────────────────┐
         ▼                                                                     ▼
  [3 Coaches & Growth Loop]                                        [6 Production Pipelines]
  1. creator-profile-coach  (init / extract / adopt / pack)        4. creator-topic-scout    (score / viral genes)
  2. creator-clone-mentor   (guide / audit / Colab pack)           5. creator-script-style   (RAG / de-AI / gate)
  3. creator-growth-retro   (BYOD retro / viral-gene evolution)    6. creator-voice-tts      (v2.6 voice QA)
         │                                                         7. creator-video-director (5 gates / FX board)
         └──────────── Viral Genes & DNA Evolution Loop ◄────────┤ 8. creator-digital-human  (~10% v2.3 avatar)
                                                                   9. creator-video-editing  (FX / subs / dual)
                                                                   ▼
                                           [Cross-Stage] 10. creator-qa-reviewer (DNA Rubric / E_DNA_DRIFT / 3-round breaker)
```

## 10-Skill Directory

| # | Skill | Group | CLI Entrypoint | Key Capabilities |
| --- | --- | --- | --- | --- |
| 1 | [`creator-profile-coach`](./skills/creator-profile-coach/SKILL.md) | Coach | `./engines/profile_coach/coach.sh` | Profile init, style extraction, inner-loop conversational preference evolution & rollback (`record-feedback` / `distill-preferences` / `apply-dna-patch` / `rollback-dna`), safe `.zip` packs |
| 2 | [`creator-clone-mentor`](./skills/creator-clone-mentor/SKILL.md) | Coach | `./engines/clone_mentor/mentor.sh` | L0/L1/L2 preflight checklists, domain cue cards, real FFT audio audit & Drive-persistent Colab notebooks |
| 3 | [`creator-growth-retro`](./skills/creator-growth-retro/SKILL.md) | Coach | `./engines/growth_retro/retro.sh` | Zero-crawler BYOD ingest, 5-funnel diagnosis, roadmap evolution & schema-validated `public/` patching |
| 4 | [`creator-topic-scout`](./skills/creator-topic-scout/SKILL.md) | Production | `./engines/topic_scout/scout.sh` | Explainable topic scoring, saturation penalty, clean title drafts & `topic_brief.json` handoff |
| 5 | [`creator-script-style`](./skills/creator-script-style/SKILL.md) | Production | `./engines/script_style/script.sh` | BM25 style anchor retrieval, de-AI/compliance linter, 0-residue cue stripping & `>=90%` review gate |
| 6 | [`creator-voice-tts`](./skills/creator-voice-tts/SKILL.md) | Production | `./engines/voice_tts/voice.sh` | Boundary-safe lexicon, mixed ZH/EN pace lock, room-tone tail repair, equal-power stitching & `Qwen3-TTS` commands |
| 7 | [`creator-video-director`](./skills/creator-video-director/SKILL.md) | Production | `./engines/video_director/director.sh` | Theme-aware treatments, 5 hard gates on `shotlist.json`, zero-CDN offline HTML storyboard |
| 8 | [`creator-digital-human`](./skills/creator-digital-human/SKILL.md) | Production | `./engines/digital_human/avatar.sh` | ~10% restrained avatar planning, `87f` single-chunk padding, `v2.3` Colab pack, 6 QA gates & `ffmpeg` overlay |
| 9 | [`creator-video-editing`](./skills/creator-video-editing/SKILL.md) | Production | `./engines/video_editing/edit.sh` | 3-step DNA FX loop (`fx-plan` / `fx-generate` / `fx-insert`), concise subtitle gate, theme tokens, 160px cover audit & `-11 LUFS` dual masters |
| 10 | [`creator-qa-reviewer`](./skills/creator-qa-reviewer/SKILL.md) | QA | `./engines/qa_reviewer/review.sh` | Per-author DNA rubrics, anti-homogenization `E_DNA_DRIFT` gate & 3-round blind verdict breaker |

## Switch Community Style Packs in One Command

Two anonymized benchmark public packs are included out of the box: `tech-warm-paper` (warm paper `#FAF7F2`, warm orange `#B4531A`, ~10% restrained avatar) and `geek-dark-minimal` (dark charcoal `#111318`, tech blue `#38BDF8`, 0% avatar). Importing a public pack instantly switches themes and grammar while keeping your local `private/` directory intact:

```bash
# Initialize your creator profile
./engines/profile_coach/coach.sh init --target ./my-profile --preset tech-warm-paper

# Export and switch to geek-dark-minimal while preserving ./my-profile/private/
./engines/profile_coach/coach.sh export-pack --profile community-profiles/geek-dark-minimal --out /tmp/geek-dark.zip
./engines/profile_coach/coach.sh import-pack --pack /tmp/geek-dark.zip --target ./my-profile

# Verify updated theme tokens immediately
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
1. `python3 scripts/privacy_release_gate.py --root . --strict --json` (zero media/weights, zero crawlers via AST, image face check when images exist, and optional `--extra-blocklist-file`)
2. All root unit & full 10-Skill end-to-end integration tests (including dual-engine DNA evolution)
3. All 10 individual engine test suites plus `retro.sh security-check` (13 stages total)

## Roadmap & Baseline Reviews

- [x] **Phase 1 — Open spec foundation + 2 cold-start coach Skills + zero-real-person release gate** (Independent review `9.5/10`, see [`docs/reviews/phase_1_review.md`](docs/reviews/phase_1_review.md))
- [x] **Phase 2 — 3rd coach Skill (`creator-growth-retro`) + 6 production Skills + bilingual docs** (Independent review `9.6/10`, see [`docs/reviews/phase_2_review.md`](docs/reviews/phase_2_review.md))
- [ ] **Phase 3 — Full end-to-end production run with local private creator profile & iterative PR refinements**
- [ ] **Phase 4 — Final video QA delivery & public open-source launch**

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

We also thank the open-source community and knowledge-creator channels whose public storytelling structure, pacing, and visual craft inspired parts of this workflow (zero private or restricted data is included in this repository).

## License

[MIT License](./LICENSE)
