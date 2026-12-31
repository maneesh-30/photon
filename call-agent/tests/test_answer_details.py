"""The call summary must show the sources an answer cited, and only those."""
import asyncio

from orchestrator import answer_details
from test_ack import _orch_with


def _evidence(id_: str, locator: str) -> dict:
    return {"id": id_, "source_type": "code", "locator": locator, "snippet": "x"}


RESULT = {
    "answer": "Three tries [ev_aa, ev_bb], then it stops [ev_aa].",
    "abstained": False,
    "tool_trace": [{"evidence": [
        _evidence("ev_cc", "unused.py:L1-L2"),
        _evidence("ev_bb", "b.py:L1-L2"),
        _evidence("ev_aa", "a.py:L1-L2"),
    ]}],
}


def test_only_cited_sources_are_kept_once_and_in_order():
    details = answer_details("why three?", RESULT)
    assert [s["locator"] for s in details["sources"]] == ["a.py:L1-L2", "b.py:L1-L2"]
    assert details["question"] == "why three?" and details["answered"]


def test_a_question_it_could_not_answer_is_marked():
    details = answer_details("what is the wifi password?", {"answer": "I don't know.", "abstained": True})
    assert not details["answered"] and details["sources"] == []


def test_an_unsure_answer_is_left_to_follow_up():
    assert not answer_details("why three?", {**RESULT, "confidence": "low"})["answered"]


def test_an_answer_is_saved_with_its_question():
    o = _orch_with(answer_delay=0.0)
    saved = []

    async def record(role, name, text, ident=None, details=None):
        saved.append(details)

    o._record_transcript = record
    asyncio.run(o._handle_turn("what database does it use?"))
    assert saved[-1]["question"] == "what database does it use?"
