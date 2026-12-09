"""Tests for tools/privacy_scan.py.

Planted values are assembled at run time (string concatenation) so this file
itself stays clean under the scanner.
"""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("privacy_scan", ROOT / "tools" / "privacy_scan.py")
privacy_scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(privacy_scan)

AT = "@"
PLANTED = {
    "email": "jo.doe" + AT + "mailbox-provider.io",
    "private_ip": "192." + "168.4.20",
    "home_path": "C:" + "\\Users\\" + "jdoe\\projects",
    "phone": "+1 " + "415 555 " + "0134",
    "github_token": "gh" + "p_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
    "openai_style_key": "s" + "k-" + "abcdefghijklmnopqrstuvwx",
    "aws_key": "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "private_key": "-----BEGIN RSA " + "PRIVATE KEY-----",
}


@pytest.mark.parametrize(("kind", "value"), list(PLANTED.items()))
def test_each_kind_is_caught_and_masked(kind, value):
    findings = privacy_scan.scan_text(f"x = '{value}'\n", "f.py", None, [])
    assert any(f": {kind}: " in f for f in findings), findings
    assert all(value not in f for f in findings)


@pytest.mark.parametrize(
    "text",
    [
        "Author: 77688451+someone" + AT + "users.noreply.github.com",
        "Committer: noreply" + AT + "github.com",
        "contact: support" + AT + "example.com",
        "path: /home/runner/work and C:" + "\\Users\\<you>\\repo",
        "Ticket TCK-1001 error E-512 invoice INV-12345 seats 120",
        "Docs IP 192.0.2.10 and localhost 127.0.0.1",
    ],
)
def test_allowed_public_values_pass(text):
    assert privacy_scan.scan_text(text, "f", None, []) == []


def test_terms_reported_by_number_only(tmp_path):
    secret = "Zyx" + "wvut"
    findings = privacy_scan.scan_text(f"hello {secret.lower()} there", "f", [secret], [])
    assert findings == ["f:1: personal term #1"]


def test_allowlist_strips_exact_public_strings():
    term = "Exa" + "mplename"
    allowed = "https://" + term.lower() + ".dev"
    assert privacy_scan.scan_text(f"site: {allowed}", "f", [term], [allowed]) == []
    assert privacy_scan.scan_text(f"name: {term}", "f", [term], [allowed])


def test_load_terms_skips_comments(tmp_path):
    p = tmp_path / "terms.txt"
    p.write_text("# comment\n\nalpha\n beta \n", encoding="utf-8")
    assert privacy_scan.load_terms(str(p)) == ["alpha", "beta"]
    assert privacy_scan.load_terms(str(tmp_path / "missing.txt")) is None


needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@needs_git
def test_staged_and_history_modes(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "tester")
    _git(repo, "config", "user.email", "tester" + AT + "example.com")
    (repo / "clean.txt").write_text("nothing to see\n", encoding="utf-8")
    _git(repo, "add", ".")
    assert privacy_scan.main(["--staged", "--root", str(repo)]) == 0
    _git(repo, "commit", "-q", "-m", "clean")

    (repo / "leak.txt").write_text("ip " + PLANTED["private_ip"] + "\n", encoding="utf-8")
    _git(repo, "add", ".")
    assert privacy_scan.main(["--staged", "--root", str(repo)]) == 1
    _git(repo, "commit", "-q", "-m", "leak")
    (repo / "leak.txt").unlink()
    _git(repo, "commit", "-q", "-am", "remove leak")
    capsys.readouterr()
    assert privacy_scan.main(["--all", "--root", str(repo)]) == 0
    assert privacy_scan.main(["--history", "--root", str(repo)]) == 1
    assert "private_ip" in capsys.readouterr().out


def test_require_terms_without_list_is_usage_error(tmp_path):
    missing = str(tmp_path / "nope.txt")
    assert privacy_scan.main(["--all", "--root", str(tmp_path), "--terms", missing,
                              "--require-terms"]) == 2


def test_github_domain_itself_is_not_allowed():
    findings = privacy_scan.scan_text("someone" + AT + "github.com", "f", None, [])
    assert any(": email: " in f for f in findings)


# --- commit identity rule (history mode) -------------------------------------------------
# Values are built at run time so this file stays clean under the scanner.
OWNER = "12345" + "+owner" + AT + "users.noreply.github.com"
DISPLAY = "Zebra" + "quill Person"


@pytest.fixture()
def id_repo(tmp_path, monkeypatch):
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("PRIVACY_OWNER_EMAIL", raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    terms = tmp_path / "terms.txt"
    terms.write_text("zebraquill\n", encoding="utf-8")
    return repo, terms


def _commit_as(repo, name, email, message="change"):
    path = repo / "f.txt"
    previous = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(previous + "x\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "-c", f"user.name={name}", "-c", f"user.email={email}",
         "commit", "-q", "-m", message)


def _history(repo, terms):
    return privacy_scan.main(["--history", "--root", str(repo), "--terms", str(terms),
                              "--owner-email", OWNER])


@needs_git
def test_owner_noreply_with_display_name_passes(id_repo):
    repo, terms = id_repo
    _commit_as(repo, DISPLAY, OWNER)
    assert _history(repo, terms) == 0


@needs_git
def test_display_name_with_other_email_fails(id_repo, capsys):
    repo, terms = id_repo
    _commit_as(repo, DISPLAY, "dev" + AT + "example.com")
    assert _history(repo, terms) == 1
    assert "author name:1: personal term #1" in capsys.readouterr().out


@needs_git
def test_terms_in_commit_message_still_fail(id_repo, capsys):
    repo, terms = id_repo
    _commit_as(repo, "tester", OWNER, message="notes from zebraquill")
    assert _history(repo, terms) == 1
    assert "message:1: personal term #1" in capsys.readouterr().out


@needs_git
@pytest.mark.parametrize(
    "lookalike",
    [
        "99999" + "+owner" + AT + "users.noreply.github.com",   # right domain, wrong id
        "12345" + "+owner" + AT + "users-noreply-github.com",   # wrong domain
        "12345" + "+owner" + AT + "users.noreply.github.com.io",  # suffix trick
    ],
)
def test_lookalike_noreply_gets_no_exemption(id_repo, lookalike):
    repo, terms = id_repo
    _commit_as(repo, DISPLAY, lookalike)
    assert _history(repo, terms) == 1
