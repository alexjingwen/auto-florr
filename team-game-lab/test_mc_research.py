"""离线验证 Minecraft 官方资料获取、版本隔离和失败恢复。"""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mc_research as research


class Response(io.BytesIO):
    def __init__(self, page, status=200):
        super().__init__(page if isinstance(page, bytes) else page.encode("utf-8"))
        self.status = status


def guide(day="2023-06-05", title="How to craft", text="One wood block makes four planks."):
    return Response(f'<meta property="article:published_time" content="{day}T00:00:00Z"/>'
                    f"<h1>{title}</h1><p>{text}</p>")


def item(url, day="02 Jan 2025", title="How to collect wood"):
    return (f"<item><title>{title}</title><pubDate>{day} 17:00:00 Z</pubDate>"
            f'<a10:link href="{url}"/></item>')


def feed(*items):
    xml = ('<?xml version="1.0" encoding="utf-16"?>'
           '<rss xmlns:a10="http://www.w3.org/2005/Atom"><channel>'
           + "".join(items) + "</channel></rss>")
    return Response(xml.encode("utf-16-le"))


def release(version, change):
    return Response(f"<h1 class='heading'>Minecraft: Java Edition {version}</h1><ul><li>{change}</li></ul>")


def manifest(latest="26.2"):
    return Response(json.dumps({"latest": {"release": latest, "snapshot": "26.3-pre1"}}))


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        http = patch("mc_research.http.client.HTTPSConnection")
        self.connection = http.start()
        self.addCleanup(http.stop)
        self.client = self.connection.return_value

    def lookup(self, topic="wood", version="26.1"):
        return research.lookup(topic, version, self.directory)

    def test_guide_ignores_navigation_scripts_and_footer(self):
        text = "A wood block can be made into four planks."
        self.client.getresponse.return_value = Response(
            "<nav>Get wood block tree four planks in this fake menu</nav>"
            "<h1>How to craft</h1><script>collect wood block tree and four planks</script>"
            f"<p>{text}</p><footer>collect a wood block and four planks</footer>")
        result = self.lookup()
        self.assertEqual(result["excerpt"], text)
        self.assertEqual(result["status"], "fresh")
        self.assertTrue(result["checkedAt"])
        self.connection.assert_called_once_with("www.minecraft.net", timeout=research.TIMEOUT)
        self.assertEqual(self.client.request.call_args.args, ("GET", "/en-us/article/how-craft"))
        self.assertNotIn("Authorization", self.client.request.call_args.kwargs["headers"])
        self.assertFalse((self.directory / "mc_guide_policy.json").exists())

    def test_current_and_latest_never_get_mixed(self):
        self.client.getresponse.side_effect = [
            manifest(), release("26.1", "Added a new type of block."),
            release("26.2", "Changed the mining speed of blocks.")]
        result = self.lookup("updates")
        self.assertEqual(result["version"], "26.1")
        self.assertEqual(result["verifiedFor"], "26.1")
        self.assertIs(result["appliesToGame"], True)
        self.assertEqual(result["latestRelease"], "26.2")
        self.assertEqual(result["excerpt"], "Added a new type of block.")
        self.assertIn("mining", result["latestExcerpt"])
        self.assertTrue(result["source"].endswith("26-1"))
        self.assertTrue(result["latestSource"].endswith("26-2"))
        self.assertEqual(self.connection.call_args_list[0].args[0], "piston-meta.mojang.com")
        self.assertEqual(self.lookup("updates")["status"], "cached")
        self.assertEqual(self.client.request.call_count, 3)

    def test_generic_guide_does_not_inherit_requested_version(self):
        self.client.getresponse.side_effect = [
            guide(text="Collect the new wood only in Java Edition 26.2. Trees provide wood."), feed()]
        for status in ("fresh", "cached"):
            result = self.lookup()
            self.assertEqual(result["status"], status)
            self.assertEqual(result["excerpt"], "Trees provide wood.")
            self.assertIsNone(result["verifiedFor"])
            self.assertIsNone(result["appliesToGame"])
        file, = self.directory.glob("*.json")
        file.write_text(json.dumps(dict(result, status="fresh", excerpt="Collect wood only in 26.1.1.")))
        self.client.getresponse.side_effect = [guide(title="Wood in Bedrock Edition")]
        self.assertEqual(self.lookup()["status"], "unavailable")

    def test_discovers_one_verified_recent_guide_and_caches_it(self):
        url = research._ARTICLES + "how-to-collect-wood"
        text = "Collect wood by breaking trees."
        self.client.getresponse.side_effect = [
            guide(), feed(item(url), item("https://example.invalid/wood", "04 Jan 2025"),
                          item(url + "?other", "03 Jan 2025"), item(url + "/../wood", "03 Jan 2025"),
                          item(url + "-older", "01 Jan 2025"), item(url + "-future", "02 Jan 2099"),
                          item(url + "-bedrock", "03 Jan 2025", "Bedrock guide to wood")),
            guide("2025-01-02", "How to collect wood", text)]
        result = self.lookup()
        self.assertEqual((result["source"], result["excerpt"]), (url, text))
        self.assertEqual(result["publishedAt"], "2025-01-02")
        self.assertEqual(self.lookup()["status"], "cached")
        self.assertEqual([c.args[1] for c in self.client.request.call_args_list], [
            "/en-us/article/how-craft", "/en-us/feeds/community-content/rss",
            "/en-us/article/how-to-collect-wood"])

    def test_feed_or_candidate_failure_preserves_curated_source(self):
        url = research._ARTICLES + "how-to-collect-wood"
        for index, responses in enumerate((
            [TimeoutError()], [Response("<bad>")], [Response("<!DOCTYPE rss><rss/>")],
            [feed(item(url, "bad date"), item(url, "01 Jan 2023"), item(url, title="A tree"))],
            [feed(item(url)), Response("moved", 302)],
            [feed(item(url)), guide("2025-01-03", "How to collect wood")],
            [feed(item(url)), guide("2025-01-02", "How to survive the Nether")],
            [feed(item(url)), guide("2025-01-02", "How to collect wood", "A very different subject.")],
        )):
            with self.subTest(index=index):
                self.client.getresponse.side_effect = [guide()] + responses
                before = self.client.request.call_count
                result = self.lookup(version=f"26.{index}")
                self.assertEqual(result["source"], research._ARTICLES + "how-craft")
                self.assertEqual(result["status"], "fresh")
                self.assertEqual(self.client.request.call_count - before, 1 + len(responses))

    def test_matching_release_needs_only_two_requests(self):
        self.client.getresponse.side_effect = [
            manifest("1.21.4"), Response("<h1>Minecraft Java Edition 1.21.4</h1>"
                                        "<p>Fixed an inventory issue.</p>")]
        result = self.lookup("updates", "1.21.4")
        self.assertEqual(result["status"], "fresh")
        self.assertEqual(result["latestExcerpt"], "")
        self.assertEqual(self.client.request.call_count, 2)

    def test_version_prefix_and_snapshot_cannot_pass(self):
        for version in ("26.1.1", "26.1 Pre-release 1", "26.1 RC1"):
            self.client.getresponse.side_effect = [
                manifest("26.1"), release(version, "Added new blocks since 26.1.")]
            result = self.lookup("updates")
            self.assertEqual(result["status"], "unavailable")
            self.assertEqual(result["excerpt"], "")
            self.assertEqual(result["latestRelease"], "26.1")
        self.assertFalse(list(self.directory.iterdir()))

    def test_arbitrary_url_and_untrusted_version_never_requested(self):
        with self.assertRaises(ValueError):
            self.lookup("https://example.invalid")
        with self.assertRaises(ValueError):
            research._get("https://www.minecraft.net/en-us/article/../another-page")
        self.connection.assert_not_called()
        self.client.getresponse.return_value = manifest("../../outside")
        result = self.lookup("updates", "path/../../escape")
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["version"], "unknown")
        self.assertIsNone(result["latestRelease"])
        self.assertEqual(self.client.request.call_count, 1)

    def test_unavailable_and_no_follow(self):
        for page in (Response("redirect", 302), Response("a" * (research.MAX_BYTES + 1)),
                     Response("<h1>Wood</h1>Menu only"), Response("denied", 403)):
            before = self.client.request.call_count
            self.client.getresponse.return_value = page
            result = self.lookup()
            self.assertEqual(result["status"], "unavailable")
            self.assertEqual(result["excerpt"], "")
            self.assertEqual(self.client.request.call_count, before + 1)

    def test_expiry_network_failure_and_per_version_cache(self):
        content = "<h1>How to craft</h1><p>One wood block makes four planks!</p>"
        self.client.getresponse.side_effect = [
            Response(content), Response(content), TimeoutError("secret"), Response(content)]
        with patch("mc_research.time.time", return_value=100000):
            old = self.lookup()
            self.assertEqual(self.lookup(version="26.1.1")["status"], "fresh")
        with patch("mc_research.time.time", return_value=100000 + 6 * 3600 - 1):
            self.assertEqual(self.lookup()["status"], "cached")
        with patch("mc_research.time.time", return_value=100000 + 6 * 3600):
            stale = self.lookup()
            self.assertEqual(stale["status"], "stale")
            self.assertEqual(stale["checkedAt"], old["checkedAt"])
            self.assertNotIn("secret", stale["error"])
            self.assertEqual(self.lookup()["status"], "fresh")
        self.assertEqual(len(list(self.directory.iterdir())), 2)

    def test_cache_source_mismatch_rejected(self):
        self.client.getresponse.return_value = Response(
            "<h1>How to craft</h1><p>One wood block makes four planks!</p>")
        result = self.lookup()
        path, = self.directory.glob("*.json")
        path.write_text(json.dumps(dict(result, source="https://example.invalid")), encoding="utf-8")
        self.client.getresponse.side_effect = TimeoutError()
        self.assertEqual(self.lookup()["status"], "unavailable")
        self.assertEqual(self.connection.call_count, 2)


if __name__ == "__main__":
    unittest.main()
