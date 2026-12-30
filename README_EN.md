# Open Creator Studio 2.0

[CI workflow](./.github/workflows/ci.yml) · [MIT](./LICENSE)

[简体中文](./README.md) · [Direct editing](./docs/guides/direct-editing.md) · [Optional installation](./docs/guides/skill-installation.md)

Watch the footage, listen to the original sound and refine the cut in one conversation. Specify the files, intervals and uses you have permission for. You can start without a project, a revision ID or a Skill installation.

## See the cut

> Use this recording only. Show the result at 7–12.5 seconds, then the first three seconds of setup. Replay the result once. Keep the original sound.

| What do you want to check? | What you get |
| --- | --- |
| Was there a pause before the click? | `ocs peek` makes an MP4 with source time and sound, plus optional stills |
| Does showing the result first work? | `ocs render` joins and replays clips in the requested order. It can also mix audio and add subtitles to an existing cut |

Skip either command when your assistant can already view, listen and edit. Ask for another half second in the same conversation.

## Try it with a test recording

On macOS or Linux, use Python 3.11+, FFmpeg with libx264, and ffprobe. Download the source and enter the checkout root (for example, `cd open-creator-studio`).
This example uses only a test pattern and a tone in a temporary directory.

```bash
./scripts/ocs --list
sample="$(mktemp -d)"
ffmpeg -nostdin -v error -f lavfi -i testsrc2=s=320x180:r=24:d=13 \
  -f lavfi -i sine=frequency=440:duration=13 -c:v libx264 -c:a aac "$sample/source.mp4"
./scripts/ocs peek --source "$sample/source.mp4" --start 7 --end 12.5 --out "$sample/check"
./scripts/ocs render --source "$sample/source.mp4" \
  --segment 7 12.5 --segment 0 3 --segment 7 12.5 --out "$sample/cut.mp4"
```

Open the files named in each `output` field. In `check/peek.mp4`, the clock at the bottom left starts at seven seconds. The 14-second `cut.mp4` has no preview clock and ends with a 5.5-second replay. The files stay in the temporary directory.

## Where to go next

| Goal | Guide |
| --- | --- |
| Cut your own footage, mix a voice and background audio, add SRT | [Direct editing and troubleshooting](./docs/guides/direct-editing.md) |
| Give a local assistant editing guidance | [Install, upgrade or restore the single optional Skill](./docs/guides/skill-installation.md) · [Short preference card](./docs/reference/preferences.md) |
| Request voice, likeness, a retrospective or a profile | [Specialized tasks and permissions](./docs/reference/on-demand.md) |
| Continue a project or keep versioned approvals and reviews | [Optional `ocs workbench` project mode](./docs/guides/workbench.md) · [Offline gallery](./docs/guides/workbench-gallery.md) · [Engines and profiles](./docs/usage.md) |
| Explore the design | [Original sound interface](./docs/reference/workbench-media.md) · [Editor probe](./docs/reference/editor-probe.md) · [Earlier design](./docs/MASTER_PLAN.md) |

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
