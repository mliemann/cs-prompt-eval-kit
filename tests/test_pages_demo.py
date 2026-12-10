"""The Pages demo: `cspek snapshot` must build a self-contained static site that works under
any sub-path (e.g. /cs-prompt-eval-kit/ on GitHub Pages) and can be embedded."""

import re

from cs_eval_kit.cli import main

from .conftest import PROMPTS

ATTR = re.compile(r'\b(?:src|href)="([^"]*)"')
ALLOWED_EXTERNAL = {"https://marlonliemann.com"}


def _build(tmp_path):
    runs = str(tmp_path / "runs")
    assert main(["demo", "--tickets", str(tmp_path / "t.jsonl"), "--prompts", str(PROMPTS),
                 "--runs", runs]) == 0
    site = tmp_path / "_site"
    assert main(["snapshot", "--runs", runs, "--out", str(site)]) == 0
    return site


def test_snapshot_builds_a_static_site(tmp_path):
    site = _build(tmp_path)
    for name in ("index.html", "tokens.css", "app.css", "app.js", "state.js"):
        assert (site / name).is_file(), name


def test_snapshot_uses_only_relative_links(tmp_path):
    site = _build(tmp_path)
    html = (site / "index.html").read_text(encoding="utf-8")
    links = ATTR.findall(html)
    assert links
    for link in links:
        if link in ALLOWED_EXTERNAL or link.startswith("#"):
            continue
        assert not link.startswith(("/", "http:", "https:", "//", "file:")), link
        assert (site / link).is_file(), link


def test_snapshot_can_be_embedded(tmp_path):
    html = (_build(tmp_path) / "index.html").read_text(encoding="utf-8").lower()
    assert "x-frame-options" not in html
    assert "frame-ancestors" not in html
    assert 'http-equiv="content-security-policy"' not in html


def test_read_only_mode_shows_the_demo_banner():
    from cs_eval_kit.web.server import WEB_DIR

    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "Demo on synthetic data, read-only." in js
    assert "https://marlonliemann.com" in js


def test_demo_page_explains_itself_in_plain_language(tmp_path):
    html = (_build(tmp_path) / "index.html").read_text(encoding="utf-8")
    for heading in ("What you're looking at", "Why it matters", "What it solves"):
        assert f"<h2>{heading}</h2>" in html, heading
    assert "What the numbers mean" in html
    assert "Shows the method, not real company or customer figures." in html
