import json
import tempfile
import unittest

from playwright.sync_api import expect
from pydantic_ai.messages import ModelResponse, ToolCallPart

from test_ravix_browser import live_browser, send
from test_ravix_cover import Generator, demo, respond


class Versions(Generator):
    def __init__(self):
        super().__init__()
        self.files = []
        self.originals = []

    def __call__(self, request):
        result = super().__call__(request)
        if request.url.path == "/release_task":
            self.originals.append(self.audio)
            tagged = bytearray(self.audio)
            tagged[-50] = len(self.originals)
            self.audio = bytes(tagged)
            self.files.append(self.audio)
        return result


def revise(messages, info):
    context = json.loads(messages[0].parts[0].content)
    versions = context.get("versions", [])
    if not versions:
        return respond(messages, info)
    first = versions[0]
    prompt = "Metal" if len(versions) == 1 else first["prompt"] + ", softer guitars"
    strength = 0.8 if len(versions) == 1 else first["cover_strength"]
    return ModelResponse(parts=[ToolCallPart("cover", dict(src_audio=first["src_audio"],
        reference_audio=first["reference_audio"], prompt=prompt, cover_strength=strength))])


class History(unittest.TestCase):
    def test_compare_three_versions_with_original(self):
        generator = Versions()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, generator, model=revise)) as login:
            page = login()
            versions = page.get_by_label("Версия трека")
            for number, request in enumerate(("Сделай Psychosocial в стиле джаз", "Теперь метал",
                                              "Как первая версия, но гитары мягче"), 1):
                send(page, request)
                expect(page.locator("#prompt")).to_be_enabled(timeout=10000)
                expect(versions).to_have_value(str(number))
            self.assertEqual(len(generator.releases), 3)
            self.assertEqual(generator.releases[-1]["prompt"], "Uptempo jazz, softer guitars")
            self.assertEqual(generator.releases[-1]["audio_cover_strength"], 0)
            self.assertEqual(len(set(generator.originals)), 1)
            page.route("https://fonts.**", lambda route: route.abort())
            page.reload(wait_until="domcontentloaded")
            for width, height in ((1280, 720), (390, 844)):
                page.set_viewport_size({"width":width, "height":height})
                expect(page.locator("#downloadBtn")).to_be_visible()
                controls = [page.locator("#" + name).bounding_box() for name in
                            ("prevTrackBtn", "playBtn", "nextTrackBtn", "downloadBtn")]
                for left, right in zip(controls, controls[1:]):
                    self.assertLessEqual(left["x"] + left["width"], right["x"])
                page.locator("#playBtn").click(timeout=1500)
                page.wait_for_function("document.querySelector('audio').currentTime > 0")
                page.locator("audio").evaluate("a => {a.pause(); a.currentTime = 0}")
            page.set_viewport_size({"width":1280, "height":720})
            expect(versions.locator("option")).to_have_count(4)
            other = login()
            expect(other.locator("#chatList")).not_to_contain_text("Psychosocial")
            for n, data in enumerate(generator.files, 1):
                versions.select_option(str(n))
                url = page.locator("audio").evaluate("a => a.src")
                self.assertEqual(other.request.get(url).status, 404)
                self.assertEqual(page.request.get(url).body(), data)
                with page.expect_download() as downloaded:
                    page.locator("#downloadBtn").click()
                self.assertEqual(downloaded.value.path().read_bytes(), data)
            versions.select_option(index=0)
            expect(page.locator("#downloadBtn")).to_be_hidden()
            source = page.locator("audio").evaluate("a => a.src")
            self.assertEqual(page.request.get(source).body(), generator.originals[0])
