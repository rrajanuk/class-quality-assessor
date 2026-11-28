from src.redact import find_names, leftovers, redact_segments


def test_vocative_and_midsentence_names_removed():
    segs = [
        {"start": 1, "end": 2, "text": "Zorblat, what is the answer?"},
        {"start": 3, "end": 4, "text": "Good. Now ask quenby to try."},
        {"start": 5, "end": 6, "text": "Well done Quenby and zorblat."},
        {"start": 7, "end": 8, "text": "Call me on 9876543210 or a@b.com"},
    ]
    out, names = redact_segments(segs)
    text = " ".join(s["text"] for s in out)
    assert {"zorblat", "quenby"} <= names
    assert "orblat" not in text.lower() and "quenby" not in text.lower()
    assert "9876543210" not in text and "a@b.com" not in text
    assert leftovers([s["text"] for s in out], names) == []


def test_class_vocabulary_is_kept():
    names = find_names(["Today we learn chess. Remember the knight moves. Homework is easy."])
    assert names == set()
