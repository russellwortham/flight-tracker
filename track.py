"""Check flight prices with SerpApi and write prices.json. Standard library only."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
CONFIG = HERE / "config.json"
OUTPUT = HERE / "prices.json"
MAX_HISTORY = 240
NO_RESULTS = "hasn't returned any results"
CENTRAL = ZoneInfo("America/Chicago")


def get(path, **params):
    params["api_key"] = os.environ["SERPAPI_KEY"]
    url = f"https://serpapi.com/{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=90) as response:
        return json.load(response)


def current_slot(now=None):
    """Two slots per Central day, one check in each: never more than two checks a day."""
    now = (now or datetime.now(timezone.utc)).astimezone(CENTRAL)
    return f"{now:%Y-%m-%d} {'morning' if now.hour < 12 else 'evening'}"


def hour_window(cfg):
    """SerpApi's end hour is inclusive: 20 means up to 9:00 PM."""
    first = int(cfg["depart_no_earlier_than"][:2])
    hours, minutes = map(int, cfg["arrive_no_later_than"].split(":"))
    last = hours if minutes else hours - 1
    return f"{first},23,0,{last}"


def build_params(search, cfg):
    params = {
        "engine": "google_flights",
        "hl": "en",
        "gl": "us",
        "currency": cfg["currency"],
        "adults": cfg["adults"],
        "departure_id": search["from"],
        "arrival_id": search["to"],
        "outbound_date": search["date"],
        "outbound_times": hour_window(cfg),
        "stops": cfg["max_stops"] + 1,  # SerpApi: 1 = nonstop, 2 = one stop or fewer
        "sort_by": 2,  # price
        "deep_search": "true",
        "type": 2,
    }
    if search.get("return_date"):
        params.update(type=1, return_date=search["return_date"], return_times=hour_window(cfg))
    return params


def matches(option, search, cfg):
    """Re-check the rules here, so a loose API filter can't let a bad flight through."""
    legs = option.get("flights") or []
    if not legs or not option.get("price") or len(legs) - 1 > cfg["max_stops"]:
        return False
    depart = legs[0]["departure_airport"]["time"]
    arrive = legs[-1]["arrival_airport"]["time"]
    # Times are local, "YYYY-MM-DD HH:MM", so they compare correctly as text.
    return (
        depart >= f"{search['date']} {cfg['depart_no_earlier_than']}"
        and arrive <= f"{search['date']} {cfg['arrive_no_later_than']}"
    )


def explain_empty(data, search, cfg):
    """Say why a search gave no price, for the run log."""
    options = (data.get("best_flights") or []) + (data.get("other_flights") or [])
    if not options:
        return data.get("error") or "SerpApi returned no flights"
    priced = [o for o in options if o.get("price")]
    return f"{len(options)} flights returned, {len(priced)} with a price, 0 within the limits"


def summarize(data, search, cfg):
    options = (data.get("best_flights") or []) + (data.get("other_flights") or [])
    options = [o for o in options if matches(o, search, cfg)]
    insights = data.get("price_insights") or {}
    result = {
        "price": None,
        "flight": None,
        "level": insights.get("price_level"),
        "typical": insights.get("typical_price_range"),
        "url": (data.get("search_metadata") or {}).get("google_flights_url"),
    }
    if options:
        best = min(options, key=lambda o: o["price"])
        legs = best["flights"]
        result["price"] = best["price"]
        result["flight"] = {
            "airline": " + ".join(dict.fromkeys(leg.get("airline", "?") for leg in legs)),
            "depart": legs[0]["departure_airport"]["time"],
            "arrive": legs[-1]["arrival_airport"]["time"],
            "stops": len(legs) - 1,
            "via": [stop.get("id") for stop in best.get("layovers") or []],
        }
    return result


def main():
    cfg = json.loads(CONFIG.read_text())
    old = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else {"searches": []}
    previous = {s["id"]: s for s in old["searches"]}
    active = [s for s in cfg["searches"] if date.fromisoformat(s["date"]) >= date.today()]
    if not active:
        print("All trips are in the past. Nothing to check.")
        return 0

    slot = current_slot()
    if old.get("last_slot") == slot:
        print(f"Already checked this {slot.split()[1]}. No searches used.")
        return 0

    left = get("account.json").get("total_searches_left", 0)
    print(f"Searches left this month: {left}")
    if left < cfg["min_searches_left"] + len(active):
        print("Too few searches left. Keeping the last prices.")
        return 0

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    results, failures = [], 0
    for search in active:
        entry = {**previous.get(search["id"], {}), **search}
        # A changed route or date starts a new history.
        before = previous.get(search["id"], {})
        if any(before.get(k) != search.get(k) for k in ("from", "to", "date", "return_date")):
            entry = dict(search)
        history = entry.get("history", [])
        try:
            data = get("search.json", **build_params(search, cfg))
            if data.get("error") and NO_RESULTS not in data["error"]:
                raise RuntimeError(data["error"])
            found = summarize(data, search, cfg)
            entry["checked"] = now
            if found["price"] is None:
                # An empty search does not prove that there is no flight: keep the last good price.
                entry["misses"] = entry.get("misses", 0) + 1
                print(f"{search['label']}: no result ({explain_empty(data, search, cfg)}). Keeping {entry.get('price')}")
            else:
                entry.update(found, price_at=now, misses=0)
                history = (history + [[now, entry["price"]]])[-MAX_HISTORY:]
                print(f"{search['label']}: {entry['price']}")
        except (urllib.error.URLError, TimeoutError, RuntimeError, ValueError, KeyError) as error:
            failures += 1
            entry["misses"] = entry.get("misses", 0) + 1
            print(f"{search['label']}: failed ({type(error).__name__}: {error})")
        entry["history"] = history
        results.append(entry)

    OUTPUT.write_text(
        json.dumps({"last_slot": slot, "currency": cfg["currency"], "adults": cfg["adults"], "searches": results}, indent=1) + "\n"
    )
    return 1 if failures else 0  # a failed run makes GitHub notify you


if __name__ == "__main__":
    sys.exit(main())
