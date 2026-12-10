from datetime import datetime, timedelta

from astro import sun_times_utc, is_day
from daily_stats import summarize_part, split_day_night


def test_sun_times_warsaw_midsummer_and_winter():
    sr, ss = sun_times_utc(52.23, 21.01, "2025-06-21")
    # lokalnie ok. 04:14 i 21:00 (CEST = UTC+2) -> UTC ok. 02:14 i 19:00
    assert 1.9 < sr.hour + sr.minute / 60 < 2.6
    assert 18.7 < ss.hour + ss.minute / 60 < 19.4
    sr, ss = sun_times_utc(52.23, 21.01, "2025-12-21")
    assert (ss - sr) < timedelta(hours=8.5)              # krotki dzien zimowy


def test_is_day():
    sr, ss = sun_times_utc(52.23, 21.01, "2025-04-12")
    assert is_day(sr + timedelta(hours=1), sr, ss)
    assert not is_day(sr - timedelta(minutes=1), sr, ss)
    assert not is_day(ss, sr, ss)


def _readings(n, **vals):
    t0 = datetime(2025, 4, 12, 6, 0)
    return [{"t": t0 + timedelta(minutes=10 * i), **vals} for i in range(n)]


def test_summarize_mean_and_precip_sum():
    r = _readings(60, temp=10.0, wind=2.0, precip=0.1)       # 10 h, komplet
    s = summarize_part(r, 10)
    assert s["temp"] == 10.0 and s["wind"] == 2.0
    assert s["precip"] == 6.0                                # SUMA, nie srednia
    assert s["n_temp"] == 60


def test_summarize_low_coverage_gives_none_not_zero():
    r = _readings(10, temp=10.0, precip=0.0)                 # 10 z 60 oczekiwanych
    s = summarize_part(r, 10)
    assert s["temp"] is None and s["precip"] is None


def test_summarize_missing_parameter_is_none():
    r = _readings(60, temp=10.0)                             # brak wiatru i opadu
    s = summarize_part(r, 10)
    assert s["temp"] == 10.0
    assert s["wind"] is None and s["precip"] is None


def test_split_day_night_covers_all():
    sr, ss = sun_times_utc(52.23, 21.01, "2025-04-12")
    t0 = sr.replace(hour=0, minute=0)
    r = [{"t": t0 + timedelta(minutes=10 * i), "temp": 1.0} for i in range(144)]
    day, night = split_day_night(r, sr, ss)
    assert len(day) + len(night) == 144
    assert 60 < len(day) < 90                                # kwiecien: ok. 13-14 h dnia
