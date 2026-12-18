"""Read-only checks for the public README and the stable release it advertises."""
from html.parser import HTMLParser
from io import BytesIO
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlparse

import mistune
from PIL import Image
import requests

REPO = "CasaVargas/beltr-releases"
RELEASES = f"https://github.com/{REPO}/releases"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
SITE = "https://beltr.app"
DL = "https://dl.beltr.app/"
BADGE = f"https://img.shields.io/github/v/release/{REPO}?style=flat-square&color=cf365d&label=stable"
SHOTS = {f"/Screenshots/{name}.webp" for name in ("cinematic-scoring", "host-music", "host-party")}
INSTALLERS = {
    "exe": "Beltr-Setup-{}.exe", "mac": "Beltr-{}-arm64.dmg",
    "linux": "Beltr-{}-x86_64.AppImage", "deb": "Beltr-{}-amd64.deb",
    "linux-arm64": "Beltr-{}-arm64.AppImage", "deb-arm64": "Beltr-{}-arm64.deb",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links, self.images, self.words = [], {}, []
        self.feed(html)
        self.text = " ".join("".join(self.words).split())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.links.append(attrs.get("href", ""))
        elif tag == "img":
            self.images[attrs.get("src", "")] = attrs

    def handle_data(self, data):
        self.words.append(data)


def readme(markdown):
    render = mistune.create_markdown(escape=False, plugins=["table"])
    page = Page(render(markdown))
    required = {SITE + "/", RELEASES, RELEASES + "/latest", "SUPPORT.md", SITE + "/privacy",
                SITE + "/pricing", SITE + "/changelog", SITE + "/screenshots"}
    missing = required.union(DL + key for key in INSTALLERS) - set(page.links)
    require(not missing, f"Missing README links {sorted(missing)}")
    require(set(page.images) == {BADGE, SITE + "/beltr-logo.svg", *(SITE + s for s in SHOTS)},
            "Review README badge, logo and screenshot URLs")
    require(all(i.get("alt", "").strip() for i in page.images.values()), "Missing image alt text")
    require(not re.search(r"\bv\d+\.\d+\.\d+\b|nothing uploaded", page.text, re.I),
            "Remove hardcoded release versions or absolute upload claims")
    for url in page.links:
        require(url in required or url in {DL + k for k in INSTALLERS} or
                (url.startswith(SITE + "/") and urlparse(url).netloc == "beltr.app"),
                f"Unexpected README link {url}")
    return page


def version(tag):
    require(re.fullmatch(r"v\d+\.\d+\.\d+", tag), f"Expected stable tag, got {tag}")
    return tuple(map(int, tag[1:].split(".")))


def stable(release, event):
    tag = release["tag_name"]
    current = version(tag)
    require(not release["draft"] and not release["prerelease"], "Latest release is not stable")
    if event:
        require(current >= version(event), f"Latest is still {tag}, waiting for {event}")
    return tag


def installer(release, key, redirect):
    tag = release["tag_name"]
    name = INSTALLERS[key].format(tag[1:])
    url = f"{RELEASES}/download/{tag}/{name}"
    asset = next((a for a in release["assets"] if a["name"] == name), None)
    require(asset and asset["state"] == "uploaded" and asset["size"] > 0 and
            asset["browser_download_url"] == url, f"Missing or incomplete stable asset {name}")
    actual = (redirect or "no location").split("?")[0]
    require(redirect == url, f"{DL + key} returned {actual}, expected {url}")
    return url


def screenshot(path, gallery, data):
    attrs = gallery.images.get(path)
    require(attrs, f"{path} is no longer in the live screenshot gallery")
    with Image.open(BytesIO(data)) as image:
        require(image.format == "WEBP" and image.size == (int(attrs["width"]), int(attrs["height"])),
                f"Wrong format or dimensions for {path}")
        image.load()
        dark, light = image.convert("L").getextrema()
        require(light - dark > 30,
                f"Blank screenshot {path}")


def check():
    page = readme(Path("README.md").read_text())
    require(Path("SUPPORT.md").is_file(), "Missing SUPPORT.md")
    with requests.Session() as session:
        def get(url):
            response = session.get(url, timeout=20)
            response.raise_for_status()
            return response

        # Shared runner IPs can exhaust the anonymous GitHub API quota.
        token = os.getenv("GITHUB_TOKEN")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        latest = session.get(API, headers=headers, timeout=20)
        latest.raise_for_status()
        release = latest.json()
        tag = stable(release, os.getenv("RELEASE_TAG"))
        print(f"Checking stable release {tag}")
        require(f"<title>stable: {tag}</title>" in get(BADGE).text,
                f"Stable badge does not show {tag}")
        require("<svg" in get(SITE + "/beltr-logo.svg").text, "Missing logo")
        pages = {url: get(url).text for url in sorted(set(page.links)) if url.startswith(SITE + "/")}
        require(f'id="{tag}"' in pages[SITE + "/changelog"], f"Changelog missing {tag}")
        for fact in ("$19.99", "5 songs free", "2 devices"):
            for source, text in [("README", page.text), ("pricing", pages[SITE + "/pricing"])]:
                require(fact in text.replace("two devices", "2 devices"), f"Check {fact} in {source}")
        if SITE + "/product.json" in pages.get(SITE + "/", ""):
            product = get(SITE + "/product.json").json()
            require(product["stable"]["tag"] == tag, f"Site release summary is behind {tag}")
        for url in (RELEASES, RELEASES + "/latest"):
            response = session.head(url, allow_redirects=True, timeout=20)
            response.raise_for_status()
            if url.endswith("/latest"):
                require(response.url == RELEASES + "/tag/" + tag, "Incorrect latest release link")
        print("README links, stable badge, pricing and changelog passed")
        gallery = Page(pages[SITE + "/screenshots"])
        for path in sorted(SHOTS):
            data = get(SITE + path).content
            screenshot(path, gallery, data)
            require(data == get(SITE + path + "?release=" + tag).content,
                    f"Cached image differs from the release copy of {path}")
            print("Verified", path)
        failures = []
        for key in INSTALLERS:
            try:
                response = session.head(DL + key, allow_redirects=False, timeout=20)
                require(response.status_code == 302, f"{DL + key} returned {response.status_code}")
                url = installer(release, key, response.headers.get("Location"))
                # HEAD follows the signed GitHub URL without downloading an installer.
                result = session.head(url, allow_redirects=True, timeout=20)
                require(result.status_code == 200, f"{url} returned {result.status_code}")
                print("Verified", url)
            except ValueError as error:
                failures.append(str(error))
            except requests.RequestException as error:
                failures.append(f"{DL + key} failed with {type(error).__name__}")
        if failures:
            sys.exit("\n".join(failures))


if __name__ == "__main__":
    try:
        check()
    except requests.RequestException as error:
        # Avoid printing temporary signed download URLs in public logs.
        status = error.response.status_code if error.response is not None else type(error).__name__
        url = error.request.url.split("?")[0] if error.request is not None else "request"
        sys.exit(f"Could not verify {url} ({status})")
