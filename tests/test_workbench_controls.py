"""Controls that must stay green throughout the transition."""
from tests.workbench_fixture import BLANK, TEXT, TITLE, WorkbenchCase, read, write


class WorkbenchControls(WorkbenchCase):
    def test_unmarked_speech(self):
        short = self.lint(self.profile(), TEXT.replace("日期的顺序", "日期顺序"))
        self.assertEqual(short["spoken_chars"], 399)
        self.assertTrue(short["ok"], short["findings"])
        plain = self.lint(self.profile(BLANK), TEXT)
        self.assertEqual(plain["spoken_chars"], 400)
        self.assertTrue(plain["ok"], plain["findings"])

    def test_single_title_and_cover(self):
        profile = self.profile()
        target = read(profile / "public/channel_dna.json")["platforms"][0]["platform"]
        args = ("--profile", profile, "--platform", target)
        script = self.root / "short.txt"
        script.write_text("打开筛选，查看选中的行。", encoding="utf-8")
        lint = self.ocs("script_style", "lint", *args, "--script", script, "--title", TITLE)
        self.assertTrue(lint["ok"], lint["findings"])
        self.assertEqual(lint["title_report"]["platform"], target)
        spec = {"headline": "开源表格实测", "subject_area_ratio": 0.8, "ratio": "16:9"}
        for contrast, accepted in ((7, True), (1, False)):
            path = write(self.root / "cover.json", dict(spec, contrast_ratio_160px=contrast))
            report = self.ocs("video_editing", "cover-audit", *args, "--spec", path)
            self.assertEqual(report["ok"], accepted, report)
            if not accepted:
                self.assertIn("E_COVER_LOW_CONTRAST_160PX", {e["code"] for e in report["errors"]})

    def test_single_platform_profile(self):
        target, manifest = self.package(self.profile(single=True))
        self.assertEqual(manifest["platforms"], [target])
        self.assertEqual(list(manifest["platform_copies"]), [target])
        self.assertTrue(manifest["ready_for_delivery"])

    def test_continuous_source(self):
        self.source()
        self.check_clip(self.video)
        self.assertEqual(self.screen_states(self.video), [(False, False), (True, False), (True, True)])
        for preset, segments in ((self.profile(), 1), (self.profile(BLANK), 3)):
            with self.subTest(profile=preset.name, segments=segments):
                director, media, qa = self.checks(preset, self.shots(preset, segments=segments))
                self.assertTrue(director["ok"], director["errors"])
                self.assertTrue(media["ok"], media["violations"])
                self.assertEqual(media["real_media_ratio"], 1)
                self.assertTrue(media["verified_real_media_shots"])
                self.assertFalse(qa["p0_codes"], qa["drifts"])

    def test_text_and_mock_ui_do_not_prove_capture(self):
        self.source()
        profile = self.profile()
        for medium in ("saas_text_card", "mock_ui_demo"):
            with self.subTest(medium=medium):
                _, media, qa = self.checks(profile, self.shots(profile, medium=medium))
                self.assertEqual(media["real_media_ratio"], 0)
                self.assertEqual(media["verified_real_media_shots"], [])
                self.assertTrue(media["render_blocked"])
                self.assertIn("E_MISSING_REQUIRED_REAL_MEDIA", qa["p0_codes"])

    def test_required_media_cannot_be_replaced_by_a_confirmation(self):
        self.source()
        profile = self.profile()
        self.assert_gap_blocked(profile)
        self.assert_gap_blocked(profile, other_media=True)

    def test_critical_evidence_policy_across_all_four_commands(self):
        self.source()
        profile = self.profile()
        for purpose, medium, kind, expected in (
            (None, "result_replay", "replay", False),
            ("record_demo", "result_replay", "replay", False),
            (None, "real_screencast", "replay", False),
            ("record_demo", "bespoke_kinetic_diagram", "diagram", False),
            (None, "real_screencast", "capture", True),
            ("record_demo", "real_screencast", "capture", True),
            ("illustration", "bespoke_kinetic_diagram", "diagram", True),
            ("result_replay", "result_replay", "replay", True),
        ):
            with self.subTest(purpose=purpose, medium=medium, kind=kind):
                path = self.shots(profile, medium=medium)
                data = read(path)
                shot = data["shots"][0]
                shot["source_kind"] = kind
                if kind != "diagram":
                    shot["visual_kind"] = "screencast"
                gap = data["asset_gap_list"][0]
                if purpose:
                    gap["gap_type"] = purpose
                else:
                    del gap["gap_type"]
                write(path, data)
                director, media, qa = self.checks(profile, path)
                master = self.master(profile, path)
                self.assertEqual([r["ok"] for r in (director, media, qa, master)], [expected] * 4)
                self.assertEqual(media["unfulfilled_p0_asset_gaps"], [] if expected else [gap])
                self.assertEqual(media["real_media_ratio"], int(kind == "capture"))
                if not expected:
                    self.assertIn("E_UNFULFILLED_P0_ASSET_GAP", qa["p0_codes"])
