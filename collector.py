
import re
import json
import os
import requests
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

SOURCE = "https://mountainweather.ca/data/DOGFTP.HTM"

DATA_DIR = Path("data")
LATEST_FILE = DATA_DIR / "latest.json"
SEASON_FILE = DATA_DIR / "season.json"

TZ = ZoneInfo("America/Edmonton")

DATA_DIR.mkdir(exist_ok=True)


def read_source():
    response = requests.get(
        SOURCE,
        timeout=30,
        headers={"User-Agent": "KickingHorseSnowTracker/1.0"}
    )
    response.raise_for_status()
    return response.text


def parse_report(html):
    # Preserve the report's preformatted rows.
    text = re.sub(r"<[^>]+>", "", html)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)

    report_date = re.search(
        r"(\d{1,2})-(\d{1,2})-(20\d{2})", text
    )

    if report_date:
        report_year = int(report_date.group(3))
    else:
        report_year = datetime.now(TZ).year

    # Columns:
    # Month Day Time Battery Air RH HN24 HST HS
    # HourPrecip 24HourPrecip PrecipGauge

    pattern = re.compile(
        r"^\s*(\d{1,2})\s+(\d{1,2})\s+(\d{1,4})"
        r"\s+([\d.]+)\s+(-?[\d.]+)\s+(\d+)"
        r"\s+(\d+)\s+(\d+)\s+(\d+)"
        r"\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)",
        re.MULTILINE
    )

    rows = []

    for match in pattern.finditer(text):
        (
            month, day, clock, battery, air, humidity,
            hn24, hst, hs, hourly_precip,
            daily_precip, gauge
        ) = match.groups()

        month = int(month)
        day = int(day)
        clock = int(clock)

        hour = clock // 100
        minute = clock % 100

        if hour > 23 or minute > 59:
            continue

        year = report_year

        if month > 6 and datetime.now(TZ).month < 7:
            year -= 1
        elif month < 7 and datetime.now(TZ).month > 6:
            year += 1

        try:
            timestamp = datetime(
                year, month, day, hour, minute, tzinfo=TZ
            )
        except ValueError:
            continue

        rows.append({
            "timestamp": timestamp,
            "air_temp_c": float(air),
            "humidity": int(humidity),
            "hn24_cm": float(hn24),
            "hst_cm": float(hst),
            "snow_depth_cm": float(hs),
            "hourly_precip_mmwe": float(hourly_precip),
            "precip_24h_mmwe": float(daily_precip),
            "precip_gauge_mm": float(gauge)
        })

    if not rows:
        raise RuntimeError(
            "No Dogtooth observations found. "
            "The source format may have changed."
        )

    return sorted(rows, key=lambda row: row["timestamp"])


def season_identifier(now):
    # July 1 begins a new tracking season.
    start_year = now.year if now.month >= 7 else now.year - 1
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text())
    return default


def save_json(path, data):
    path.write_text(
        json.dumps(data, indent=2) + "\n"
    )


def main():
    html = read_source()
    rows = parse_report(html)

    latest = rows[-1]
    now = datetime.now(TZ)

    season = load_json(SEASON_FILE, {
        "season_id": season_identifier(now),
        "season_total_cm": 0.0,
        "last_timestamp": None,
        "last_hn24_cm": None
    })

    season_id = season_identifier(now)

    if season["season_id"] != season_id:
        season = {
            "season_id": season_id,
            "season_total_cm": 0.0,
            "last_timestamp": None,
            "last_hn24_cm": None
        }

    previous_time = season.get("last_timestamp")
    previous_hn24 = season.get("last_hn24_cm")

    if previous_time:
        previous_time = datetime.fromisoformat(previous_time)

    fresh = 0.0

    new_rows = [
        row for row in rows
        if previous_time is None or row["timestamp"] > previous_time
    ]

    if previous_time is None:
        # First installation: establish a baseline.
        # Do not pretend the last 24h equals season snowfall.
        fresh = 0.0

    else:
        for row in new_rows:
            current_hn24 = row["hn24_cm"]

            if previous_hn24 is not None:
                difference = current_hn24 - previous_hn24

                # A falling board reading can mean settling
                # or that the board has been cleared.
                if difference > 0:
                    fresh += difference

            previous_hn24 = current_hn24

    # Retain the last known board value if no newer
    # source observation has appeared.
    if new_rows:
        season["last_timestamp"] = (
            latest["timestamp"].isoformat()
        )
        season["last_hn24_cm"] = latest["hn24_cm"]

    elif previous_time is None:
        season["last_timestamp"] = (
            latest["timestamp"].isoformat()
        )
        season["last_hn24_cm"] = latest["hn24_cm"]

    season["season_total_cm"] = round(
        float(season["season_total_cm"]) + fresh, 1
    )

    result = {
        "station": "Dogtooth Snow Study Plot",
        "elevation_m": 2060,
        "fresh_snow_cm": round(fresh, 1),
        "snow_24h_cm": round(latest["hn24_cm"], 1),
        "season_total_cm": round(
            season["season_total_cm"], 1
        ),
        "air_temp_c": round(latest["air_temp_c"], 1),
        "snow_depth_cm": round(latest["snow_depth_cm"], 1),
        "hourly_precip_mmwe": round(
            latest["hourly_precip_mmwe"], 1
        ),
        "updated": datetime.now(
            TZ
        ).isoformat(),
        "source_time": latest["timestamp"].isoformat(),
        "source": SOURCE
    }

    save_json(LATEST_FILE, result)
    save_json(SEASON_FILE, season)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
