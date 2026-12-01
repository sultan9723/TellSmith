"""Span-based evidence resolution (system design D2) and visible failures (D3).

Pure-function tests: TranscriptLine rows are built in memory, no database needed.
"""
import uuid
from datetime import datetime, timedelta, timezone

from app.live_routes import _dedupe_title, _question_title, _resolve_evidence, _resolve_excerpt, _similar_existing
from app.models import TranscriptLine

T0 = datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc)


def line(n: int, text: str, speaker: str = "speaker-0") -> TranscriptLine:
    return TranscriptLine(
        id=uuid.uuid4(), live_session_id=uuid.uuid4(), line_id=f"L{n}",
        speaker_participant_id=None, speaker_external_participant_id=speaker,
        speaker_identity=speaker, text=text, occurred_at=T0 + timedelta(seconds=n),
        source="tab-audio-deepgram",
    )


LINES = [
    line(1, "So the main thing is lead routing."),
    line(2, "Enterprise leads should go to the enterprise team,", "speaker-2"),
    line(3, "and everything else goes to the SDR queue.", "speaker-2"),
    line(4, "Can we also log every routing decision?", "speaker-1"),
]


def test_substring_inside_one_line_resolves_to_the_span_not_the_whole_line():
    entry = _resolve_excerpt("Enterprise leads should go to the enterprise team", LINES)
    assert entry["line_ids"] == ["L2"]
    assert entry["excerpt"] == "Enterprise leads should go to the enterprise team"
    assert entry["speaker_id"] == "speaker-2"


def test_whole_line_quote_still_resolves():
    assert _resolve_excerpt("So the main thing is lead routing.", LINES)["line_ids"] == ["L1"]


def test_line_id_key_is_kept_for_existing_dedupe_consumers():
    assert _resolve_excerpt("lead routing", LINES)["line_id"] == "L1"


def test_speaker_prefix_echoed_by_the_model_is_ignored():
    assert _resolve_excerpt("[speaker-1] Can we also log every routing decision?", LINES)["line_ids"] == ["L4"]


def test_whitespace_and_case_are_normalised_but_words_must_match():
    entry = _resolve_excerpt("  ENTERPRISE   leads should\ngo to", LINES)
    assert entry["line_ids"] == ["L2"]
    assert entry["excerpt"] == "Enterprise leads should go to"


def test_quote_split_across_adjacent_utterances_resolves_with_both_lines():
    entry = _resolve_excerpt("the enterprise team, and everything else goes to the SDR queue", LINES)
    assert entry["line_ids"] == ["L2", "L3"]
    assert entry["line_id"] == "L2"


def test_single_line_match_is_preferred_over_a_multi_line_one():
    assert _resolve_excerpt("SDR queue", LINES)["line_ids"] == ["L3"]


def test_span_wider_than_the_limit_does_not_resolve():
    whole = " ".join(row.text for row in LINES)
    assert _resolve_excerpt(whole, LINES) is None
    assert _resolve_excerpt(whole, LINES, max_span=4)["line_ids"] == ["L1", "L2", "L3", "L4"]


def test_words_that_are_not_in_the_transcript_never_resolve():
    assert _resolve_excerpt("Enterprise leads should go to sales", LINES) is None


def test_resolve_evidence_separates_found_from_missing_instead_of_raising():
    resolved, unresolved = _resolve_evidence({"evidence": [
        {"excerpt": "lead routing"},
        {"excerpt": "the client wants Salesforce"},
        {"excerpt": ""},
    ]}, LINES)
    assert [e["line_id"] for e in resolved] == ["L1"]
    assert unresolved == ["the client wants Salesforce", "(empty excerpt)"]


def test_no_evidence_entries_yields_nothing_rather_than_a_silent_pass():
    resolved, unresolved = _resolve_evidence({"evidence": []}, LINES)
    assert resolved == [] and unresolved == []


def test_question_titles_carry_the_question_not_a_placeholder():
    assert _question_title("What CRM are you on? We need to know before building.") == "What CRM are you on"
    assert _question_title("   ") == "Open question"
    long = "Which of the seventeen regional sales teams should receive leads from the partner portal integration"
    title = _question_title(long + "?")
    assert len(title) <= 80 and title.endswith("…")


class _Item:
    """Minimal stand-in: _similar_existing only reads .title and .id."""

    def __init__(self, title: str):
        self.id = uuid.uuid4()
        self.title = title


def test_dedupe_title_normalises_case_punctuation_and_spacing():
    assert _dedupe_title("  Route   NA leads!  ") == "route na leads"
    assert _dedupe_title("Route, NA: leads.") == _dedupe_title("route na leads")
    assert _dedupe_title(None) == ""


def test_similar_existing_collapses_rewordings_of_one_requirement():
    existing = [_Item("Route inbound leads by region")]
    assert _similar_existing("Route inbound leads by region.", existing) is existing[0]
    assert _similar_existing("route inbound leads by  region", existing) is existing[0]


def test_similar_existing_keeps_distinct_requirements_apart():
    existing = [_Item("Route inbound leads by region")]
    assert _similar_existing("Reject leads missing an email address", existing) is None
    assert _similar_existing("Capture the lead priority field", existing) is None


def test_similar_existing_keeps_enumerated_requirements_apart():
    """A trailing number is a different requirement, not a reworded one.

    "Queue evidence 1" and "Queue evidence 2" differ by one character in sixteen,
    so a character-ratio comparison alone would wrongly merge them.
    """
    existing = [_Item("Queue evidence 1")]
    assert _similar_existing("Queue evidence 2", existing) is None
    assert _similar_existing("Queue evidence 1", existing) is existing[0]


def test_similar_existing_ignores_untitled_and_empty_candidates():
    assert _similar_existing("", [_Item("Route inbound leads by region")]) is None
    assert _similar_existing("Route inbound leads by region", [_Item("   ")]) is None
