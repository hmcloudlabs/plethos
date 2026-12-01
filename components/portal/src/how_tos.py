"""
The how-tos shown on `/how-tos`, one Markdown file each in `templates/how_tos/{user,admin}/`.

A file starts with a header:

    ---
    status: available | partly | planned
    summary: "One sentence on what the how-to achieves."
    missing: "One line on what is still missing (only for partly and planned)."
    ---

The id is the start of the file name, e.g. `gp-a2-first-cluster.md` -> `gp-a2`. The files are
read as plain text, so `{{ ... }}` in a code block stays as it is.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path
import markdown

HOW_TOS_DIR = Path(__file__).resolve().parent / "templates" / "how_tos"


class Status(StrEnum):
    AVAILABLE = "available"
    PARTLY = "partly"
    PLANNED = "planned"

    @property
    def label(self) -> str:

        return _STATUS_LABELS[self]

    @property
    def badge_class(self) -> str:
        """Bootstrap class, in the colours of the cluster status badges."""

        return _STATUS_BADGE_CLASSES[self]


_STATUS_LABELS = {
    Status.AVAILABLE: "Available",
    Status.PARTLY: "Partly available",
    Status.PLANNED: "Planned",
}
_STATUS_BADGE_CLASSES = {
    Status.AVAILABLE: "text-bg-success",
    Status.PARTLY: "text-bg-warning",
    Status.PLANNED: "text-bg-secondary",
}


class Audience(StrEnum):
    USER = "user"
    ADMIN = "admin"


# The phases the user how-tos are grouped by, keyed by the letter in their id
PHASES: dict[str, str] = {
    "a": "Getting started",
    "b": "Deploy an application",
    "c": "Secure your application",
    "d": "Run and troubleshoot",
    "e": "Work together",
    "f": "Lifecycle and wrap-up",
}


@dataclass(frozen=True)
class HowTo:
    id: str
    audience: Audience
    title: str
    status: Status
    summary: str
    missing: str
    body_html: str

    @property
    def summary_html(self) -> str:
        """The summary with inline Markdown (e.g. `kubectl` as code), without the enclosing <p>."""

        return _inline_markdown(self.summary)

    @property
    def phase(self) -> str | None:
        """The phase letter of a user how-to (`gp-b2` -> `b`), None for admin how-tos."""

        return self.id[3] if self.audience is Audience.USER else None

    @property
    def sort_key(self) -> tuple[str, int]:
        """`gp-a2` -> `("gp-a", 2)`."""

        match = re.fullmatch(r"(?P<group>.*\D)(?P<number>\d+)", self.id)
        assert match is not None  # the file name was already checked by `load_how_to`
        return (match.group("group"), int(match.group("number")))


class HowToFileError(ValueError):
    """Raised when a how-to file doesn't have the expected name or format."""


def _inline_markdown(text: str) -> str:
    html = markdown.markdown(text)
    return html.removeprefix("<p>").removesuffix("</p>")


def _parse_header(text: str, path: Path) -> tuple[dict[str, str], str]:
    header_re = re.compile(r"\A---\n(?P<header>.*?)\n---\n", re.DOTALL)
    header_line_re = re.compile(
        r'^(?P<key>[a-z]+): "(?P<value>(?:[^"\\]|\\.)*)"$|^(?P<bare_key>[a-z]+): (?P<bare>\S+)$'
    )

    match = header_re.match(text)
    if match is None:
        raise HowToFileError(f"{path.name}: missing '---' header")

    fields: dict[str, str] = {}
    for line in match.group("header").splitlines():
        line_match = header_line_re.match(line)
        if line_match is None:
            raise HowToFileError(f"{path.name}: can't read header line {line!r}")

        key = line_match.group("key") or line_match.group("bare_key")
        value = line_match.group("value")
        fields[key] = value.replace('\\"', '"') if value is not None else line_match.group("bare")

    return fields, text[match.end() :]


def _parse_title(body: str, path: Path) -> tuple[str, str]:
    first, _, rest = body.lstrip("\n").partition("\n")
    if not first.startswith("# "):
        raise HowToFileError(f"{path.name}: the how-to must start with '# Title'")

    return first[2:].strip(), rest


def load_how_to(path: Path, audience: Audience) -> HowTo:
    """Reads one how-to file, raising HowToFileError if it's broken."""

    file_name_re = re.compile(r"^(?P<id>(?:gp-[a-f]\d+|op-\d+))-[a-z0-9-]+\.md$")

    name_match = file_name_re.match(path.name)
    if name_match is None:
        raise HowToFileError(f"{path.name}: file name must look like 'gp-a2-some-name.md'")

    fields, body = _parse_header(path.read_text(encoding="utf-8"), path)
    try:
        status = Status(fields.get("status", ""))
    except ValueError:
        raise HowToFileError(
            f"{path.name}: status must be one of {', '.join(s.value for s in Status)}"
        ) from None

    summary = fields.get("summary", "")
    if not summary:
        raise HowToFileError(f"{path.name}: summary is missing")

    missing = fields.get("missing", "")
    if status is not Status.AVAILABLE and not missing:
        raise HowToFileError(f"{path.name}: a '{status}' how-to needs a 'missing' line")

    title, body = _parse_title(body, path)

    return HowTo(
        id=name_match.group("id"),
        audience=audience,
        title=title,
        status=status,
        summary=summary,
        missing=missing,
        body_html=markdown.markdown(body, extensions=["fenced_code", "tables", "toc"]),
    )


@cache
def all_how_tos() -> dict[str, HowTo]:
    """Every how-to by id, loaded once. User how-tos first, each group in id order."""

    how_tos: list[HowTo] = []
    for audience in Audience:
        how_tos += sorted(
            (load_how_to(p, audience) for p in (HOW_TOS_DIR / audience.value).glob("*.md")),
            key=lambda h: h.sort_key,
        )

    return {h.id: h for h in how_tos}


def user_how_tos_by_phase() -> list[tuple[str, list[HowTo]]]:
    """
    The user how-tos that aren't planned, grouped by phase, in phase order. Phases without such a
    how-to are left out.
    """

    groups: list[tuple[str, list[HowTo]]] = []
    for letter, name in PHASES.items():
        in_phase = [
            h
            for h in all_how_tos().values()
            if h.phase == letter and h.status is not Status.PLANNED
        ]
        if in_phase:
            groups.append((name, in_phase))

    return groups


def admin_how_tos() -> list[HowTo]:
    """The admin how-tos that aren't planned."""

    return [
        h
        for h in all_how_tos().values()
        if h.audience is Audience.ADMIN and h.status is not Status.PLANNED
    ]


def planned_how_tos() -> list[HowTo]:
    return [h for h in all_how_tos().values() if h.status is Status.PLANNED]
