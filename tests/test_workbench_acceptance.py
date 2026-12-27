"""Scoped edit regressions, also runnable with python3 -B -m unittest tests.workbench_acceptance."""
from tests.workbench_fixture import BLANK, TEXT, WorkbenchCase


class ScopedEdit(WorkbenchCase):
    def test_natural_speech_at_400_chars(self):
        result = self.lint(self.profile(), TEXT)
        self.assertEqual(result["spoken_chars"], 400)
        self.assertTrue(result["ok"], [f["code"] for f in result["findings"]])

    def test_continuous_full_frame_without_overlays(self):
        self.source()
        profile = self.profile()
        for segments in (1, 3):
            with self.subTest(segments=segments):
                shots = self.shots(profile, segments=segments)
                director, media, qa = self.checks(profile, shots)
                plan = self.master(profile, shots)
                self.assertEqual(media["real_media_ratio"], 1)
                self.assertEqual(media["unfulfilled_p0_asset_gaps"], [])
                self.assertEqual(
                    [director["ok"], media["ok"], qa["ok"], plan["ok"]], [True] * 4,
                    {"media": [v["field"] for v in media["violations"]],
                     "qa": [d["field"] for d in qa["drifts"]], "master": plan.get("error")},
                )

    def test_master_target_scopes_delivery(self):
        target, manifest = self.package(self.profile())
        self.assertEqual(
            (manifest["platforms"], list(manifest["platform_copies"]), manifest["ready_for_delivery"]),
            ([target], [target], True), manifest["dedicated_assets"],
        )

    def test_original_sound_without_music(self):
        self.source()
        for profile in (self.profile(), self.profile(BLANK)):
            with self.subTest(profile=profile.name):
                plan = self.master(profile, self.shots(profile))
                self.assertTrue(plan["ok"], plan)
                verified = self.encode(plan["plan_path"])
                self.assertTrue(verified["ok"], {"measured": list(verified["masters"]), "errors": verified["errors"]})
                self.assertEqual(len(verified["masters"]), 1)

    def assert_not_a_recording(self, medium, asset):
        self.check_clip(asset)
        profile = self.profile()
        shots = self.shots(profile, medium=medium, asset=asset)
        director, media, qa = self.checks(profile, shots)
        plan = self.master(profile, shots, base=asset)
        self.assertEqual(
            (media["real_media_ratio"], media["verified_real_media_shots"],
             [g["gap_id"] for g in media["unfulfilled_p0_asset_gaps"]]),
            (0, [], ["operation"]),
            {"planned": media["planned_real_media_ratio"], "director": director["ok"],
             "blocked": media["render_blocked"], "qa": [d["field"] for d in qa["drifts"]], "master": plan["ok"]},
        )
        self.assertFalse(director["ok"])
        self.assertTrue(media["render_blocked"])
        self.assertIn("E_UNFULFILLED_P0_ASSET_GAP", qa["p0_codes"])
        self.assertFalse(plan["ok"])
        self.assertIn("E_UNFULFILLED_P0_ASSET_GAP", plan["error"])

    def test_diagram_cannot_prove_an_operation(self):
        self.source()
        diagram = self.root / "diagram.mp4"
        self.ffmpeg("-f", "lavfi", "-i",
                    "color=navy:s=160x90:r=12:d=6,drawbox=x=8:y=20:w=124:h=20:c=yellow:t=fill",
                    "-c:v", "mpeg4", diagram)
        self.assert_not_a_recording("bespoke_kinetic_diagram", diagram)

    def test_replayed_result_cannot_prove_an_operation(self):
        self.source()
        # Replay only the final two seconds three times. The click is out of range.
        replay = self.root / "replay.mp4"
        self.ffmpeg("-ss", "4", "-i", self.video, "-an", "-vf", "loop=loop=2:size=24:start=0",
                    "-t", "6", "-c:v", "mpeg4", replay)
        self.assertEqual(self.screen_states(replay), [(True, True)] * 3)
        self.assert_not_a_recording("result_replay", replay)

    def test_required_media_with_neutral_profile(self):
        self.source()
        self.assert_gap_blocked(self.profile(BLANK))
