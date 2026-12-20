"""Tonight's minimum temperature per shelter, from Open-Meteo (free, no key)."""
import json
import urllib.request

URL = "https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lng}&daily=temperature_2m_min&timezone=Asia%2FKolkata&forecast_days=2"


def tonight_min(lat, lng, timeout=4):
    with urllib.request.urlopen(URL.format(lat=lat, lng=lng), timeout=timeout) as resp:
        data = json.loads(resp.read())
    mins = data["daily"]["temperature_2m_min"]
    # tonight's low usually lands in tomorrow's early hours, so take the colder of the two days
    return min(v for v in mins if v is not None)


def refresh_all(service):
    updated, failed = 0, 0
    for sh in service.state()["shelters"]:
        try:
            service.set_min_temp(sh["id"], tonight_min(sh["lat"], sh["lng"]))
            updated += 1
        except Exception:
            failed += 1
    if updated:
        service._emit("weather", f"Tonight's lows refreshed for {updated} shelters from Open-Meteo")
    return {"updated": updated, "failed": failed}
