"""模拟检索结果、直接配方页和本地缓存，不连接攻略或模型服务。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mc_guide as guide


def hit(label):
    return f"https://minecraft.wiki {label} crafting table recipe with planks and sticks"


class GuideVersionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = dict(gameVersion="26.1", inventory=[["oak_log", 1]])
        self.start(patch.object(guide, "USER_GUIDES_DIR", self.root))
        self.start(patch("qwen_planner.send_plan", return_value={"topic": "craft"}))
        self.search = self.start(patch("qwen_planner.search_many", return_value=[]))
        self.fetch = self.start(patch("guide_lookup.fetch", return_value=""))

    def start(self, setting):
        self.addCleanup(setting.stop)
        return setting.start()

    def test_explicit_mismatches_filtered_before_limit_and_truncation(self):
        labels = ["Java Edition 26.1.1", "Minecraft 26.2", "Java版 1.21.4", "仅适用26.2版",
                  "Bedrock Edition", "基岩版", "Java Edition 26.1 Pre-release 1", "26.1 RC1",
                  "Minecraft Preview", "26.1 Snapshot 2", "25w12a", "Java 26.1 预览版"]
        valid = hit("Minecraft Java Edition 26.1")
        self.search.return_value = [hit(label) for label in labels] + [
            hit("general") + " " * 330 + "only in 26.1.1", valid]
        self.assertEqual(guide.live_guide(self.state)["hits"], [valid])
        self.fetch.assert_not_called()

    def test_measurements_dates_urls_and_block_names_are_not_versions(self):
        neutral = [hit("Java Edition 26.1 above the bedrock layer"),
                   hit("Crafting takes 2.5 seconds / 2.5秒 (2026.12.29)"),
                   hit("Screenshot preview and snapshot of your base"),
                   "https://minecraft.wiki/w/version/26.2?v=1.21.4 crafting table with planks"]
        self.search.return_value = neutral
        self.assertEqual(guide.survival_guide(self.state)["hits"], neutral)

    def test_cache_revalidates_hits_and_is_separate_by_game_version(self):
        good = hit("Java 26.1")
        self.search.return_value = [good]
        first = guide.survival_guide(self.state)
        self.assertEqual(guide.survival_guide(self.state), first)
        self.search.assert_called_once()
        path, = self.root.glob("survival-*.json")
        for revision in (4, first["facts"]["revision"]):
            stale = dict(first, facts=dict(first["facts"], revision=revision), hits=[hit("Java 26.2")])
            path.write_text(json.dumps(stale))
            self.search.reset_mock()
            self.assertEqual(guide.survival_guide(self.state)["hits"], [good])
            self.search.assert_called_once()
        self.assertEqual(guide.survival_guide(dict(self.state, gameVersion="26.1.1"))["hits"], [])

    def test_direct_recipe_respects_inline_version_and_separate_edition_heading(self):
        self.fetch.return_value = "Bedrock Edition\nUse planks for a crafting table"
        self.assertEqual(guide.live_guide(self.state)["hits"], [])
        self.fetch.return_value += (
            "\nJava Edition 26.1\nUse planks for crafting"
            "\nUse planks for crafting this recipe only in Java Edition 26.1.1"
            "\nUse planks for crafting this recipe in Minecraft Preview")
        result = guide.live_guide(self.state)
        self.assertEqual(result["outcome"], "direct_recipe")
        self.assertTrue(result["hits"][0].endswith(" Use planks for crafting"))

    def test_unknown_version_does_not_confirm_a_versioned_claim(self):
        generic = hit("basic recipe")
        self.search.return_value = [hit("Java Edition 26.2"), generic]
        result = guide.survival_guide(dict(self.state, gameVersion=None))
        self.assertEqual(result["hits"], [generic])
