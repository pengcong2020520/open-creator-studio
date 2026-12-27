# Open Creator Studio 2.0

[CI workflow](./.github/workflows/ci.yml) · [MIT](./LICENSE)

[简体中文](./README.md) · [Workbench guide](./docs/guides/workbench.md) · [Find a Skill](./docs/guides/skill-installation.md)

Open Creator Studio is a local workbench for video creators. Keep the original sound of a screen recording, cut out waits and inspect the edit list before making a preview. You can also use individual tools to revise a script, check pronunciation or analyze your own data.

## Try the offline gallery

[Browse seven local collections](./docs/guides/workbench-gallery.md), switch between the original and the effect in one player, and save a shortlist. Search for “先别告诉我答案” to see how delaying the reveal changes a race.

Give a local assistant with access to this checkout one request.

> Follow the gallery guide to create a practice workspace with all seven collections in a new folder I choose outside the repository. Open its Chinese navigation page. Use only the built-in exercises and leave my files and learning settings alone.

Episode folders use the title you choose. Open the local guide to copy a request, or open the episode notes to see where to put files and what to do next.

## Create your first episode

Use Python 3.11+ on macOS or Linux. Open the checkout root in a terminal (for example, run `cd open-creator-studio` from its parent).
Choose a new folder outside any Git repository. This exercise only creates local records. You can do it without a host app, account, media or FFmpeg.

```bash
./scripts/ocs --list
root="$HOME/创作工作台"
./scripts/ocs workbench init --root "$root" &&
  ./scripts/ocs workbench create --root "$root" --series 练习 --title 日期筛选 --platform youtube
```

Double-click **00-工作台导航.html** in the new workspace. Choose 素材准备 (prepare material), put a permitted copy in the episode’s 素材 folder, and add notes in 本期.md. Edit the suggested request before sending it to your local assistant. The guide never sends messages or scans files.

Creating another episode makes a separate folder. When you build the [offline gallery](./docs/guides/workbench-gallery.md), reopen the same page to browse it.

## Where to go next

| Goal | Start here |
| --- | --- |
| Edit a recording with its original audio | [Workbench guide](./docs/guides/workbench.md) covers permissions, edit lists, previews and review. Media processing needs FFmpeg and ffprobe |
| Develop a story or change a shot | [Direction guide (Chinese)](./docs/guides/direction.md) covers evidence, line approvals, shot choices and rollback |
| Explore a topic or check a published version | [Topic and retrospective guide](./docs/guides/workbench-insights.md) |
| Look up material or try an idea | [Reference index](./docs/guides/library.md) · [Offline gallery](./docs/guides/workbench-gallery.md) · [Editing techniques](./docs/reference/workbench-techniques.md) · [Isolated trials](./docs/guides/learning.md) |
| Connect Codex, Antigravity or another host | `./scripts/install_skills.sh --list` shows the eight Skills. [Find a task, install or remove Skills](./docs/guides/skill-installation.md) |
| Continue an existing project | [Engine commands and style profiles](./docs/usage.md) covers `profile_coach` and other existing commands. You can still use [community presets](./community-profiles/) |
| Check inputs and outputs | [Media interface](./docs/reference/workbench-media.md) · [Editor probe scope](./docs/reference/editor-probe.md) · [Profile specification](./spec/creator-dna-v1/SPEC.md) |
| Explore earlier designs | [Original Skill architecture](./docs/assets/architecture_en.svg) · [Early design](./docs/MASTER_PLAN.md) · [Workbench migration baseline](./docs/reviews/workbench-p0-baseline.md) |

The eight daily tasks cover material preparation, story development, voice, digital presenters, editing, topic selection and retrospective, independent review, and personal preferences. Choose one platform per episode. Voice and likeness require separate permission. Learning is off by default. Practice audio uses test signals.

[Installation and migration](./docs/guides/skill-installation.md) retain ten compatible engines. The scripts produce local files. Host discovery and writing into a native editor need separate verification.

## Contributing and license

[Contribute a preset, improve an engine or run the tests](./CONTRIBUTING.md). Open Creator Studio uses the [MIT License](./LICENSE).

## Acknowledgments & References

These projects, open standards and public methods informed the workflow design, motion effects and local media tools.

- [`video-shotcraft`](https://github.com/Vincentwei1021/video-shotcraft) (shot recipes and gallery in [`library.html`](https://vincentwei1021.github.io/video-shotcraft/library.html))
- [`HyperFrames`](https://github.com/heygen-com/hyperframes)
- [`herk-edit-kit`](https://github.com/nateherkai/herk-edit-kit)
- [`Remotion`](https://github.com/remotion-dev/remotion)
- [`Agent Skills`](https://github.com/agentskills/agentskills)
- [`AIHOT`](https://aihot.news/)
- [`Qwen3-TTS`](https://github.com/QwenLM/Qwen3-TTS)
- [`MuseTalk 1.5`](https://github.com/TMElyralab/MuseTalk)
- [`InfiniteTalk`](https://github.com/MeiGen-AI/InfiniteTalk)
- [`FunASR`](https://github.com/modelscope/FunASR)

We also thank the open-source community and knowledge-creator channels whose public storytelling structure, pacing, and visual craft inspired parts of this workflow.
