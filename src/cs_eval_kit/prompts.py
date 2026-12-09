"""Load versioned prompt files with a governance header.

File layout (prompts/<prompt_id>/<version>.md):

    +++
    <TOML governance header>
    +++
    ### system
    ...
    ### user
    ... {ticket_ref} {account} {subject} {body} ...
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from cs_eval_kit.io import read_text

REQUIRED_FIELDS = (
    "id",
    "version",
    "task",
    "owner_role",
    "intended_use",
    "out_of_scope",
    "forbidden_behaviors",
    "applies_to",
    "changelog",
    "gate",
)
TASKS = ("triage", "churn_flag", "reply_draft", "escalation_summary")
APPLIES_TO = ("all", "urgency:high")


class PromptError(ValueError):
    pass


@dataclass(frozen=True)
class Prompt:
    id: str
    version: str
    task: str
    header: dict
    system: str
    user: str
    path: Path = field(compare=False)

    @property
    def key(self) -> str:
        return f"{self.id}@{self.version}"

    @property
    def gate(self) -> dict:
        return dict(self.header["gate"])

    def fill(self, ticket: dict) -> tuple[str, str]:
        user = self.user.format(
            ticket_ref=ticket["id"],
            account=ticket["account"],
            subject=ticket["subject"],
            body=ticket["body"],
        )
        return self.system, user

    def applies(self, ticket: dict) -> bool:
        if self.header["applies_to"] == "urgency:high":
            return ticket["labels"]["urgency"] == "high"
        return True


def parse_prompt(text: str, path: Path) -> Prompt:
    text = text.replace("\r\n", "\n")
    parts = text.split("+++\n")
    if len(parts) < 3 or parts[0].strip():
        raise PromptError(f"{path}: missing +++ TOML header")
    header = tomllib.loads(parts[1])
    missing = [f for f in REQUIRED_FIELDS if f not in header]
    if missing:
        raise PromptError(f"{path}: governance header missing {', '.join(missing)}")
    if header["task"] not in TASKS:
        raise PromptError(f"{path}: unknown task {header['task']!r}")
    if header["applies_to"] not in APPLIES_TO:
        raise PromptError(f"{path}: unknown applies_to {header['applies_to']!r}")
    if not header["forbidden_behaviors"]:
        raise PromptError(f"{path}: forbidden_behaviors must not be empty")
    body = "+++\n".join(parts[2:])
    if "### system\n" not in body or "### user\n" not in body:
        raise PromptError(f"{path}: needs '### system' and '### user' sections")
    system_part, user_part = body.split("### user\n", 1)
    system = system_part.split("### system\n", 1)[1].strip()
    return Prompt(
        id=header["id"],
        version=header["version"],
        task=header["task"],
        header=header,
        system=system,
        user=user_part.strip(),
        path=path,
    )


def load_prompts(prompts_dir: Path, only: list[str] | None = None) -> list[Prompt]:
    """Load every prompts/<id>/<version>.md, sorted by id then version."""
    if not prompts_dir.is_dir():
        raise PromptError(f"prompts directory not found: {prompts_dir}")
    prompts = [parse_prompt(read_text(p), p) for p in sorted(prompts_dir.glob("*/*.md"))]
    keys = [p.key for p in prompts]
    dupes = {k for k in keys if keys.count(k) > 1}
    if dupes:
        raise PromptError(f"duplicate prompt versions: {', '.join(sorted(dupes))}")
    if only:
        wanted = set(only)
        prompts = [p for p in prompts if p.key in wanted or p.id in wanted]
        if not prompts:
            raise PromptError(f"no prompts match {', '.join(only)}")
    return prompts
