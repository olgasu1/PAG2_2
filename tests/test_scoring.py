import pytest

from scoring import combine, score_unit, trapezoid, SPORTS, verdict


def test_trapezoid_boundaries():
    t = SPORTS["bieganie"]["temp"]          # (-5, 7, 12, 25)
    assert trapezoid(7, *t) == 1.0
    assert trapezoid(12, *t) == 1.0
    assert trapezoid(-5, *t) == 0.0
    assert trapezoid(25, *t) == 0.0
    assert trapezoid(1, *t) == pytest.approx(0.5)       # polowa zbocza rosnacego
    assert trapezoid(18.5, *t) == pytest.approx(0.5)    # polowa zbocza malejacego


def test_trapezoid_none_and_one_sided():
    assert trapezoid(None, 0, 1, 2, 3) is None
    w = SPORTS["rower"]["wind"]
    assert trapezoid(0, *w) == 1.0
    assert trapezoid(15, *w) == 1.0
    assert trapezoid(40, *w) == 0.0
    assert trapezoid(27.5, *w) == pytest.approx(0.5)


def test_rain_penalty():
    p = SPORTS["bieganie"]["precip"]
    assert trapezoid(0.0, *p) == 1.0
    assert trapezoid(0.1, *p) == 1.0          # mzawka nie psuje oceny
    assert trapezoid(10, *p) == 0.0


def test_combine_min_vs_weighted():
    s = {"temp": 1.0, "wind": 1.0, "precip": 0.0}
    assert combine(s, "min") == 0.0                      # ulewa dyskwalifikuje
    assert combine(s, "weighted") == pytest.approx(0.7)  # wagi 0.4/0.3/0.3


def test_combine_missing_param_gives_none():
    assert combine({"temp": 1.0, "wind": None, "precip": 1.0}) is None


def test_score_unit_ideal_running_and_cycling():
    assert score_unit("bieganie", 9, 5, 0)["score_total"] == 1.0
    assert score_unit("rower", 20, 10, 0)["score_total"] == 1.0
    # temperatura idealna do biegania jest za zimna na rower
    assert score_unit("rower", 9, 5, 0)["score_total"] < 0.5


def test_verdict():
    assert verdict(None) == "brak danych"
    assert verdict(0.95) == "bardzo dobre"
