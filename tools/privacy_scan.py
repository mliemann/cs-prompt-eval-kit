#!/usr/bin/env python3
"""Privacy scan: keep personal data and secrets out of git. Standard library only.

Modes (pick one):
  --staged    staged changes (pre-commit hook)
  --all       tracked + untracked, non-ignored files in the working tree (CI)
  --history   every blob, commit message and author email in all history (pre-push)

Checks built-in patterns (emails, private IPs, home-folder paths, phone
numbers, API keys, private keys) plus an optional personal-terms list kept
OUTSIDE the repo (one term per line), from --terms or $PRIVACY_TERMS_FILE.
Exact public strings listed in .privacy-allow are ignored.
Findings are printed masked; terms are reported by number, never by value.
Exit codes: 0 clean, 1 findings, 2 usage error (e.g. --require-terms without a list).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ALLOWED_EMAIL_DOMAINS = (
    "users.noreply.github.com",
    "example.com",
    "example.org",
    "example.net",
    "anthropic.com",
)
ALLOWED_EMAIL_TLDS = (".example", ".test", ".invalid", ".localhost")
# GitHub's own committer for merges made in the web UI (exact address, not the domain).
ALLOWED_EMAILS = ("noreply@github.com",)

PATTERNS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "private_ip": re.compile(
        r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"
    ),
    "home_path": re.compile(
        r"(?:\b[A-Za-z]:[\\/]+Users[\\/]+|/Users/|/home/)"
        r"(?!<|\$|%|\{|runner\b|user\b|you\b|me\b|example\b|USERNAME\b)[A-Za-z0-9._-]+"
    ),
    "phone": re.compile(r"(?<![\w-])\+?\d{1,3}[ .-]?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])"),
    "github_token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})"),
    "openai_style_key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "aws_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "slack_token": re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}"),
    "private_key": re.compile("-----BEGIN [A-Z ]*" + "PRIVATE KEY-----"),
}

SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".woff", ".woff2")


def _git(*args: str, cwd: Path) -> bytes:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True).stdout


def mask(value: str) -> str:
    if len(value) <= 4:
        return "*" * len(value)
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


def load_terms(path: str | None) -> list[str] | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    lines = p.read_text(encoding="utf-8").splitlines()
    return [t.strip() for t in lines if t.strip() and not t.strip().startswith("#")]


def load_allow(root: Path) -> list[str]:
    p = root / ".privacy-allow"
    if not p.is_file():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()
    return [a.strip() for a in lines if a.strip() and not a.strip().startswith("#")]


def _email_allowed(value: str) -> bool:
    if value.lower() in ALLOWED_EMAILS:
        return True
    domain = value.rsplit("@", 1)[-1].lower()
    return domain.endswith(ALLOWED_EMAIL_DOMAINS) or domain.endswith(ALLOWED_EMAIL_TLDS)


def scan_text(text: str, where: str, terms: list[str] | None, allow: list[str]) -> list[str]:
    findings = []
    lowered_terms = [(i, t.lower()) for i, t in enumerate(terms or [], start=1)]
    for lineno, line in enumerate(text.splitlines(), start=1):
        for a in allow:
            line = line.replace(a, "")
        for kind, pattern in PATTERNS.items():
            for m in pattern.finditer(line):
                value = m.group(0)
                if kind == "email" and _email_allowed(value):
                    continue
                findings.append(f"{where}:{lineno}: {kind}: {mask(value)}")
        low = line.lower()
        for i, term in lowered_terms:
            if term in low:
                findings.append(f"{where}:{lineno}: personal term #{i}")
    return findings


def _decode(data: bytes) -> str | None:
    if b"\x00" in data[:8000]:
        return None
    return data.decode("utf-8", errors="replace")


def iter_staged(root: Path):
    names = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z", cwd=root)
    for name in filter(None, names.decode("utf-8").split("\x00")):
        if name.lower().endswith(SKIP_SUFFIXES):
            continue
        text = _decode(_git("show", f":{name}", cwd=root))
        if text is not None:
            yield name, text


def iter_worktree(root: Path):
    try:
        out = _git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=root)
        names = [n for n in out.decode("utf-8").split("\x00") if n]
    except (subprocess.CalledProcessError, FileNotFoundError):
        names = [str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()]
    for name in names:
        path = root / name
        if name.lower().endswith(SKIP_SUFFIXES) or not path.is_file():
            continue
        text = _decode(path.read_bytes())
        if text is not None:
            yield name.replace("\\", "/"), text


NOREPLY_RE = re.compile(r"^\d+\+[A-Za-z0-9-]+@users\.noreply\.github\.com$")


def default_owner_email(root: Path) -> str | None:
    """$PRIVACY_OWNER_EMAIL, else this clone's git user.email if it is a GitHub no-reply address."""
    env = os.environ.get("PRIVACY_OWNER_EMAIL")
    if env:
        return env
    try:
        value = _git("config", "user.email", cwd=root).decode("utf-8").strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return value if NOREPLY_RE.match(value) else None


def iter_history(root: Path, owner_email: str | None = None):
    """Every blob, every commit message, and every commit identity in all refs.

    Identity rule: an author/committer email must be an allowed address (see _email_allowed).
    Names are scanned against the terms list too, except the name of an identity whose email
    is exactly the owner's GitHub no-reply address (GitHub-button merges and reverts carry the
    owner's display name there). Lookalike addresses get no exemption.
    """
    objects = _git("rev-list", "--all", "--objects", cwd=root).decode("utf-8").splitlines()
    seen = set()
    for line in objects:
        sha, _, path = line.partition(" ")
        if not path or sha in seen or path.lower().endswith(SKIP_SUFFIXES):
            continue
        seen.add(sha)
        if _git("cat-file", "-t", sha, cwd=root).strip() != b"blob":
            continue
        text = _decode(_git("cat-file", "blob", sha, cwd=root))
        if text is not None:
            yield f"{path}@{sha[:8]}", text
    owner = (owner_email or "").strip().lower()
    fmt = "--format=%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B%x1e"
    log = _git("log", "--all", fmt, cwd=root).decode("utf-8")
    for record in filter(str.strip, log.split("\x1e")):
        sha, aname, aemail, cname, cemail, message = record.strip("\n").split("\x00", 5)
        for role, name, addr in (("author", aname, aemail), ("committer", cname, cemail)):
            if not _email_allowed(addr):
                yield f"commit {sha[:8]} {role} email", addr
            if owner and addr.strip().lower() == owner:
                continue  # the owner's display name on the owner's own no-reply identity
            yield f"commit {sha[:8]} {role} name", name
        yield f"commit {sha[:8]} message", message


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--all", action="store_true")
    mode.add_argument("--history", action="store_true")
    ap.add_argument("--terms", default=os.environ.get("PRIVACY_TERMS_FILE"))
    ap.add_argument("--require-terms", action="store_true")
    ap.add_argument("--root", default=".")
    ap.add_argument("--owner-email", default=None,
                    help="owner's GitHub no-reply address; its name field is exempt from the terms "
                         "check (default $PRIVACY_OWNER_EMAIL, else git user.email if no-reply)")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    terms = load_terms(args.terms)
    if args.require_terms and not terms:
        print("privacy scan: personal-terms list not found (set PRIVACY_TERMS_FILE)",
              file=sys.stderr)
        return 2
    allow = load_allow(root)
    if args.history:
        owner = args.owner_email or default_owner_email(root)
        items = iter_history(root, owner)
    else:
        items = (iter_staged if args.staged else iter_worktree)(root)
    findings: list[str] = []
    scanned = 0
    for where, text in items:
        scanned += 1
        findings += scan_text(text, where, terms, allow)
    label = f"{len(terms)} personal terms" if terms else "no personal-terms list"
    if findings:
        print(f"privacy scan: {len(findings)} finding(s) in {scanned} item(s) ({label}):")
        for f in findings:
            print("  " + f)
        return 1
    print(f"privacy scan: clean ({scanned} item(s), {label})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
