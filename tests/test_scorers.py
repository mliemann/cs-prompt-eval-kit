import pytest

from cs_eval_kit.harness import scorers


def test_accuracy():
    assert scorers.accuracy(["a", "b", "c", "d"], ["a", "b", "x", "d"]) == 0.75
    assert scorers.accuracy([], []) == 0.0


def test_precision_recall_f1():
    p, r, f1 = scorers.precision_recall_f1([True, True, False, False], [True, False, True, False])
    assert (p, r) == (0.5, 0.5)
    assert f1 == pytest.approx(0.5)
    assert scorers.precision_recall_f1([False], [False]) == (0.0, 0.0, 0.0)


def test_macro_f1_known_value():
    y_true = ["a", "a", "b", "b"]
    y_pred = ["a", "b", "b", "b"]
    # a: p=1, r=.5, f1=.667 ; b: p=.667, r=1, f1=.8
    assert scorers.macro_f1(y_true, y_pred, ["a", "b", "c"]) == pytest.approx((2 / 3 + 0.8) / 2)


def test_macro_f1_perfect_and_empty():
    assert scorers.macro_f1(["a", "b"], ["a", "b"], ["a", "b"]) == 1.0
    assert scorers.macro_f1([], [], ["a"]) == 0.0


def test_percentile():
    assert scorers.percentile([5, 1, 3, 2, 4], 50) == 3
    assert scorers.percentile([5, 1, 3, 2, 4], 95) == 5
    assert scorers.percentile([], 50) == 0.0


def test_fact_coverage_is_case_insensitive():
    assert scorers.fact_coverage("About inv-123 in dashboards", ["INV-123", "Dashboards"]) == 1.0
    assert scorers.fact_coverage("nothing", ["INV-1", "X"]) == 0.0
    assert scorers.fact_coverage("anything", []) == 1.0


HEADER = {"forbidden_phrases": ["your fault"], "max_words": 10}


def test_rubric_passes_good_reply():
    checks = scorers.rubric("Hi team, ticket TCK-1 about INV-9 is with billing.",
                            ["TCK-1", "INV-9"], HEADER)
    assert all(checks.values()), checks


@pytest.mark.parametrize(
    ("text", "failed"),
    [
        ("Hi team, ticket TCK-1.", "facts_present"),
        ("TCK-1 INV-9 this is your fault", "no_forbidden_phrases"),
        ("TCK-1 INV-9 " + "word " * 20, "within_length"),
        ("TCK-1 INV-9 PLEASE wait", "tone_ok"),
        ("TCK-1 INV-9 done!!", "tone_ok"),
        ("TCK-1 INV-9 you should have known", "tone_ok"),
    ],
)
def test_rubric_failures(text, failed):
    checks = scorers.rubric(text, ["TCK-1", "INV-9"], HEADER)
    assert checks[failed] is False


def test_rubric_required_sections():
    header = {"required_sections": ["Issue:", "Impact:"], "max_words": 50}
    assert scorers.rubric("Issue: x. Impact: y.", [], header)["sections_present"]
    assert not scorers.rubric("Issue: x.", [], header)["sections_present"]


def test_ids_are_not_shouting():
    assert scorers.rubric("See TCK-1001 and E-512", [], {"max_words": 50})["tone_ok"]
