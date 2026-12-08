"""The accuracy scorer must accept correct answers in any reasonable format and reject wrong ones."""
from app.services.evaluation import score

GOLD_SET = [["United Kingdom", 8019210.82], ["Europe", 1240690.73], ["Rest of World", 211679.41]]


def test_scalar_in_text_with_formatting():
    assert score("scalar", [[1452115.98]], "Revenue was £1,452,115.98 in November 2011.", [])["passed"]


def test_scalar_wrong_number_fails():
    assert not score("scalar", [[1452115.98]], "Revenue was £1,429,700.78.", [[1429700.78]])["passed"]


def test_set_from_result_rows():
    assert score("set", GOLD_SET, "UK leads.", [[r[0], r[1]] for r in GOLD_SET])["passed"]


def test_set_missing_label_fails():
    r = score("set", GOLD_SET, "", [["United Kingdom", 8019210.82], ["Europe", 1240690.73]])
    assert not r["passed"] and r["missing_labels"] == ["Rest of World"]


def test_top1_wrong_label_fails():
    assert not score("top1", [["Netherlands", 275134.86]], "EIRE is first with £275,134.86", [])["passed"]


def test_percent_ratio_equivalence_only_for_percent_cases():
    assert score("scalar", [[2.54]], "", [[0.0254]], percent=True)["passed"]
    assert not score("scalar", [[221]], "2.21", [])["passed"]


def test_rounding_tolerance():
    assert score("scalar", [[529.56]], "AOV about £529.6", [])["passed"]
    assert not score("scalar", [[529.56]], "AOV £540", [])["passed"]
