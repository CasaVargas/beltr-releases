from io import BytesIO
from pathlib import Path
import unittest

from PIL import Image
from release_page import DL, RELEASES, Page, readme, screenshot, stable, installer


class ReleasePageTests(unittest.TestCase):
    def test_links_must_be_visible(self):
        text = Path("README.md").read_text()
        readme(text)
        broken = text.replace(DL + "deb-arm64", DL + "deb") + "\n<!-- " + DL + "deb-arm64 -->"
        with self.assertRaisesRegex(ValueError, "deb-arm64"):
            readme(broken)

    def test_prereleases_drafts_and_promotion_delay(self):
        release = dict(tag_name="v1.9.0", draft=False, prerelease=False)
        self.assertEqual(stable(release, "v1.8.0"), "v1.9.0")
        for key in ("prerelease", "draft"):
            with self.assertRaises(ValueError):
                stable({**release, key: True}, None)
        with self.assertRaisesRegex(ValueError, "waiting"):
            stable(release, "v1.10.0")

    def test_wrong_architecture_and_empty_files(self):
        name = "Beltr-1.2.3-arm64.AppImage"
        url = RELEASES + "/download/v1.2.3/" + name
        asset = dict(name=name, size=123, state="uploaded", browser_download_url=url)
        release = dict(tag_name="v1.2.3", assets=[asset])
        self.assertEqual(installer(release, "linux-arm64", url), url)
        with self.assertRaises(ValueError):
            installer(release, "linux-arm64", url.replace("arm64", "x86_64"))
        asset["size"] = 0
        with self.assertRaises(ValueError):
            installer(release, "linux-arm64", url)

    def test_gallery_mismatch_and_blank_image(self):
        gallery = Page('<img src="/shot.webp" width="100" height="50">')
        data = BytesIO()
        Image.new("RGB", (100, 50)).save(data, "WEBP")
        with self.assertRaisesRegex(ValueError, "Blank"):
            screenshot("/shot.webp", gallery, data.getvalue())
        with self.assertRaisesRegex(ValueError, "gallery"):
            screenshot("/retired.webp", gallery, data.getvalue())
