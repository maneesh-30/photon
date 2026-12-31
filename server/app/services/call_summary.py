"""What a call came to: each question, its answer, and the sources behind it.

Built only from what was said and cited during the call, with no model call.
So it cannot add anything nobody said, and it still works when the AI provider
is refusing requests.
"""
from __future__ import annotations

import re

from app.services.whisper.engine import should_suggest

_CITATION = re.compile(r"\s*\[\s*ev_[0-9a-f]+(?:\s*,\s*ev_[0-9a-f]+)*\s*\]")


def _role(entry) -> str:
    return getattr(entry.role, "value", entry.role)


def _name(entry) -> str:
    """A person's name, or "Guest" when all we have is an internal id."""
    name = (entry.speaker_name or "").strip()
    return "Guest" if not name or name.startswith(("user:", "guest:")) else name


def _item(asked_by: str, question: str, answer: str, answered: bool, sources: list, at) -> dict:
    return {
        "asked_by": asked_by,
        "question": question.strip(),
        "answer": _CITATION.sub("", answer).strip(),
        "answered": answered,
        "sources": sources,
        "at": at.isoformat() + "Z",
    }


def _recorded(entries: list) -> list[dict]:
    """Turns saved with their question and sources."""
    items = []
    for i, entry in enumerate(entries):
        details = entry.details
        if not details:
            continue
        question = details["question"]
        # People talk over each other, so the line just above may not be the
        # one that asked.
        asker = next(
            (e for e in reversed(entries[:i]) if _role(e) == "human" and question in e.text), None
        )
        items.append(_item(
            _name(asker) if asker else "Guest", question, details.get("answer") or entry.text,
            details.get("answered", True), details.get("sources") or [], entry.created_at,
        ))
    return items


def _paired(entries: list) -> list[dict]:
    """Calls from before sources were saved: a question and the reply after it."""
    items = []
    for entry, reply in zip(entries, [*entries[1:], None]):
        if _role(entry) != "human" or not should_suggest(entry.text):
            continue
        answered = reply is not None and _role(reply) == "agent"
        items.append(_item(
            _name(entry), entry.text, reply.text if answered else "", answered, [], entry.created_at
        ))
    return items


def _markdown(summary: dict) -> str:
    lines = [f"# {summary['title']}", "", f"{summary['started_at'][:10]} · call {summary['slug']}"]
    if summary["people"]:
        lines.append(f"People: {', '.join(summary['people'])}")

    def section(title: str, items: list[dict]) -> None:
        if not items:
            return
        lines.extend(["", f"## {title}"])
        for item in items:
            lines.extend(["", f"**{item['question']}** ({item['asked_by']})"])
            if item["answer"]:
                lines.extend(["", item["answer"]])
            if item["sources"]:
                lines.append("")
                lines.extend(f"- {s['source_type']}: `{s['locator']}`" for s in item["sources"])

    section("Questions and answers", [i for i in summary["items"] if i["answered"]])
    section("To follow up", [i for i in summary["items"] if not i["answered"]])
    if not summary["items"]:
        lines.extend(["", "No questions were asked out loud on this call."])
    return "\n".join(lines) + "\n"


def build_summary(meeting, entries: list) -> dict:
    """`entries` are the call's transcript rows, oldest first."""
    summary = {
        "slug": meeting.slug,
        "title": meeting.title or "Call summary",
        "started_at": meeting.created_at.isoformat() + "Z",
        "minutes": (
            max(1, round((entries[-1].created_at - entries[0].created_at).total_seconds() / 60))
            if entries else 0
        ),
        "people": list(dict.fromkeys(_name(e) for e in entries if _role(e) == "human")),
        "items": _recorded(entries) or _paired(entries),
    }
    summary["markdown"] = _markdown(summary)
    return summary
