"""Tests for driver face recognition logic (no camera or models needed)."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from monitor.identity import MAX_SAMPLES, DriverCheck, FaceBook, cosine


def face(seed, noise=0.0, base=None):
    rng = np.random.default_rng(seed)
    # noise is relative to the face print's length (1), spread over its 128 numbers
    v = rng.normal(size=128) if base is None else base + rng.normal(scale=noise / np.sqrt(128), size=128)
    return v / np.linalg.norm(v)


class FakeIdentifier:
    """Returns a prepared face print for each frame (None = no face)."""

    def __init__(self, prints):
        self.prints = list(prints)

    def face_print(self, _frame):
        return self.prints.pop(0) if self.prints else None


def check_with(prints):
    check = DriverCheck(FakeIdentifier(prints), every_n_frames=1)
    for _ in prints:
        check.add(None)
    return check


ALICE = face(1)
BOB = face(2)


def test_cosine_same_and_unrelated():
    assert cosine(ALICE, ALICE) == pytest.approx(1.0)
    assert abs(cosine(ALICE, BOB)) < 0.3


def test_facebook_add_match_delete_and_persist(tmp_path):
    book = FaceBook(str(tmp_path))
    book.add("D01", [face(10 + i, 0.3, ALICE) for i in range(5)])
    book.add("D02", [face(20 + i, 0.3, BOB) for i in range(5)])
    assert [d["driver"] for d in FaceBook(str(tmp_path)).drivers()] == ["D01", "D02"]
    name, score = book.best_match(face(99, 0.3, ALICE))
    assert name == "D01" and score > 0.8
    book.delete("D01")
    assert [d["driver"] for d in book.drivers()] == ["D02"]
    with pytest.raises(KeyError):
        book.delete("D01")


def test_facebook_keeps_only_latest_samples(tmp_path):
    book = FaceBook(str(tmp_path))
    book.add("D01", [face(i, 0.2, ALICE) for i in range(MAX_SAMPLES + 10)])
    assert book.drivers()[0]["samples"] == MAX_SAMPLES


def test_check_recognizes_registered_driver(tmp_path):
    book = FaceBook(str(tmp_path))
    book.add("D02", [face(i, 0.3, BOB) for i in range(5)])
    result = check_with([face(50 + i, 0.3, BOB) for i in range(6)]).decide(book, "D01")
    assert result["driver"] == "D02" and result["status"] == "recognized"


def test_check_unknown_face_keeps_typed_id(tmp_path):
    book = FaceBook(str(tmp_path))
    book.add("D02", [face(i, 0.3, BOB) for i in range(5)])
    result = check_with([face(60 + i, 0.3, ALICE) for i in range(6)]).decide(book, "D07")
    assert result == {"driver": "D07", "status": "unknown", "score": result["score"]}
    assert result["score"] < 0.4


def test_check_registers_face_under_typed_id(tmp_path):
    book = FaceBook(str(tmp_path))
    result = check_with([face(70 + i, 0.3, ALICE) for i in range(6)]).decide(book, "D05", register=True)
    assert result["status"] == "registered"
    assert book.best_match(face(80, 0.3, ALICE))[0] == "D05"


def test_check_needs_a_clear_face(tmp_path):
    result = check_with([ALICE, None, None]).decide(FaceBook(str(tmp_path)), "D01")
    assert result["status"] == "no_face" and result["driver"] == "D01"


def test_check_only_samples_every_nth_frame():
    identifier = FakeIdentifier([ALICE] * 10)
    check = DriverCheck(identifier, every_n_frames=3, max_samples=15)
    for _ in range(9):
        check.add(None)
    assert len(check.samples) == 3


def test_personal_check_is_account_scoped_and_never_overwrites(tmp_path):
    from monitor.identity import AccountCheck
    book = FaceBook(tmp_path)
    book.add("other", [BOB] * 4)
    assert book.verify_or_enroll("own", [ALICE] * 2)["status"] == "no_face"
    assert book.verify_or_enroll("own", [ALICE] * 4)["status"] == "enrolled"
    saved = (tmp_path / "driver_faces.json").read_bytes()
    assert book.verify_or_enroll("own", [ALICE] * 3)["status"] == "verified"
    check = AccountCheck(FakeIdentifier([BOB] * 3))
    for t in range(3):
        check.add(np.zeros((8, 8, 3)), t)
        check.pending.result(timeout=2)
    result = check.decide(book, "own")
    assert result["driver"] == "own" and result["status"] == "mismatch"
    assert (tmp_path / "driver_faces.json").read_bytes() == saved


def test_session_upgrade_preserves_existing_rows(tmp_path):
    import csv
    from monitor.logger import SessionLogger, SESSION_FIELDS
    path = tmp_path / "sessions.csv"
    with path.open("w", newline="") as output:
        writer = csv.DictWriter(output, SESSION_FIELDS[:-1])
        writer.writeheader()
        writer.writerow(dict(Session_ID="S01", Notes="old, notes"))
    log = SessionLogger(tmp_path, "S02", "own")
    log.log_session(30, dict(Verification="verified"))
    log.close()
    with path.open(newline="") as source:
        old, new = csv.DictReader(source)
    assert old["Notes"] == "old, notes" and old["Verification"] == ""
    assert new["Verification"] == "verified"
