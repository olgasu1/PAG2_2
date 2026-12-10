"""Dzien/noc na podstawie wschodu i zachodu Slonca (biblioteka Astral)."""
from datetime import date as date_cls
from datetime import timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from astral import Observer
from astral.sun import sun

import config as C

_TZ = ZoneInfo(C.LOCAL_TZ)


@lru_cache(maxsize=200_000)
def _sun_times(lat_r, lon_r, date_str):
    d = date_cls.fromisoformat(date_str)
    s = sun(Observer(latitude=lat_r, longitude=lon_r), date=d, tzinfo=_TZ)
    to_utc = lambda dt: dt.astimezone(timezone.utc).replace(tzinfo=None)
    return to_utc(s["sunrise"]), to_utc(s["sunset"])


def sun_times_utc(lat, lon, date_str):
    return _sun_times(round(lat, 2), round(lon, 2), date_str)


def is_day(t_utc, sunrise_utc, sunset_utc):
    return sunrise_utc <= t_utc < sunset_utc
