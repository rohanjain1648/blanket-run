"""Tonight's weather per shelter, from Open-Meteo (free, no key).

For the hours from now until 9 AM tomorrow (IST) we take the lowest air
temperature, the lowest "feels like" temperature (wind chill included) and the
lowest visibility. Classes follow IMD: cold-wave level at an actual minimum of
4 C or less in the plains, and fog categories by visibility.
"""
import json
import time
import urllib.request
from datetime import datetime, timedelta, timezone

URL = (
    "https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lng}"
    "&hourly=temperature_2m,apparent_temperature,visibility&timezone=Asia%2FKolkata&forecast_days=2"
)
IST = timezone(timedelta(hours=5, minutes=30))


def tonight(lat, lng, timeout=4, now=None):
    with urllib.request.urlopen(URL.format(lat=round(float(lat), 4), lng=round(float(lng), 4)), timeout=timeout) as resp:
        data = json.loads(resp.read())
    return summarise(data["hourly"], now=now)


def summarise(hourly, now=None):
    now = datetime.fromtimestamp(now if now is not None else time.time(), IST)
    start = now.replace(minute=0, second=0, microsecond=0)
    end = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    if now.hour < 9:  # already past midnight: tonight ends this morning
        end = now.replace(hour=9, minute=0, second=0, microsecond=0)
    temps, feels, vis = [], [], []
    for i, stamp in enumerate(hourly["time"]):
        t = datetime.fromisoformat(stamp).replace(tzinfo=IST)
        if start <= t <= end:
            for arr, out in ((hourly.get("temperature_2m"), temps), (hourly.get("apparent_temperature"), feels), (hourly.get("visibility"), vis)):
                if arr and arr[i] is not None:
                    out.append(arr[i])
    return {
        "minTempC": min(temps) if temps else None,
        "feelsMinC": min(feels) if feels else None,
        "minVisM": min(vis) if vis else None,
    }


def refresh_all(service):
    updated, failed = 0, 0
    for sh in service.snapshot()["shelters"]:
        try:
            service.set_weather(sh["id"], tonight(sh["lat"], sh["lng"]))
            updated += 1
        except Exception:
            failed += 1
    if updated:
        service._emit("weather", f"Tonight's lows, feels-like and fog refreshed for {updated} places from Open-Meteo")
    return {"updated": updated, "failed": failed}


def for_new_spot(lat, lng):
    try:
        return tonight(lat, lng, timeout=3)
    except Exception:
        return {}
