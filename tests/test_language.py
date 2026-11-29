"""Malayalam and Hindi phrase tables, the language warning, and the conclusion rule."""
from src.features import PHRASES_HI, PHRASES_ML, RX, _is_question, normalise
from src.report import _latin, to_pdf
from src.rubric import score
from tests.test_rubric import _features


def _match(key: str, text: str) -> bool:
    return bool(RX[key].search(normalise(text)))


def test_english_phrases_still_match():
    assert _match("greeting", "Hello everyone")
    assert _match("homework", "your homework for today")


def test_malayalam_phrases_match_in_script_and_romanised():
    assert _match("greeting", "നമസ്കാരം കുട്ടികളേ")
    assert _match("rapport", "സുഖമാണോ")
    assert _match("praise", "നന്നായിട്ടുണ്ട്")       # trailing * lets the word carry on
    assert _match("praise", "adipoli")
    assert not _match("praise", "nannayilla-xyz kollamilla".replace("kollam", "kollan"))


def test_hindi_phrases_match_in_script_and_romanised():
    assert _match("greeting", "नमस्ते बच्चों")
    assert _match("rapport", "आप कैसे हैं")
    assert _match("teach_start", "aaj hum colours seekhenge")


def test_every_table_row_is_a_known_category():
    for table in (PHRASES_ML, PHRASES_HI):
        assert set(table) <= set(RX) | {"question"}


def test_question_words_count_without_a_question_mark():
    assert _is_question("what is this?")
    assert _is_question("ഇത് നല്ലതാണോ")
    assert not _is_question("this is a cat.")


def test_non_english_class_gets_a_warning_and_low_confidence():
    f = _features()
    f["meta"].update({"language": "ml", "language_share": 0.9})
    r = score(f)
    assert "Malayalam" in r["meta"]["language_warning"]
    assert r["confidence"] == "low"
    f["meta"].update({"language": "en", "language_share": 0.95})
    assert "language_warning" not in score(f)["meta"]


def test_mixed_class_names_the_other_language():
    f = _features()
    f["meta"].update({"language": "en", "language_share": 0.4, "language_votes": {"en": 2, "hi": 3}})
    assert "Hindi" in score(f)["meta"]["language_warning"]


def _conclusion(f: dict) -> int:
    return next(c["score"] for c in score(f)["tutor"]["criteria"] if c["name"] == "Conclusion")


def test_conclusion_is_scored_on_how_much_wrap_up_there_is():
    full = _features()
    lone = _features()
    lone["transcript"]["evidence"]["recap"] = []
    none = _features()
    none["transcript"]["evidence"].update({"recap": [], "goodbye": []})
    assert _conclusion(full) > _conclusion(lone) > _conclusion(none)
    assert _conclusion(lone) <= 3


def test_pdf_copes_with_other_scripts():
    assert "?" not in _latin("Said നമസ്കാരം കുട്ടികളേ, then नमस्ते")
    assert "[wording in another script]" in _latin("Said നമസ്കാരം")
    f = _features()
    f["meta"].update({"language": "ml", "language_share": 0.9})
    r = score(f)
    r["reviewer_note"] = "Greeted with നമസ്കാരം"
    assert to_pdf(r)[:4] == b"%PDF"
