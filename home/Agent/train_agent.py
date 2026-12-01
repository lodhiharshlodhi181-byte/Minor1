import os
from datetime import date
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parents[2] / ".env")

RAILCORE_API_KEY = os.getenv("RAILCORE_API_KEY")
RAILCORE_BASE_URL = "https://ir.railcore.tech/v1"
WEEKDAY_CODES = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


class RailCoreError(Exception):
    def __init__(self, message, status_code=502, code="PROVIDER_ERROR"):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _request_data(path, params):
    if not RAILCORE_API_KEY:
        raise RailCoreError(
            "RailCore is not configured. Set RAILCORE_API_KEY in the server .env.",
            status_code=503,
            code="PROVIDER_NOT_CONFIGURED",
        )

    try:
        response = requests.get(
            f"{RAILCORE_BASE_URL}/{path}",
            headers={"Accept": "application/json", "X-RailCore-Key": RAILCORE_API_KEY},
            params=params,
            timeout=15,
        )
    except requests.Timeout as error:
        raise RailCoreError(
            "RailCore did not respond in time. Please try again.",
            status_code=504,
            code="PROVIDER_TIMEOUT",
        ) from error
    except requests.RequestException as error:
        raise RailCoreError(
            "Could not connect to RailCore. Please try again later.",
            status_code=502,
            code="PROVIDER_UNAVAILABLE",
        ) from error

    try:
        payload = response.json()
    except ValueError as error:
        raise RailCoreError(
            "RailCore returned an invalid response.",
            status_code=502,
            code="INVALID_PROVIDER_RESPONSE",
        ) from error

    if not isinstance(payload, dict):
        raise RailCoreError(
            "RailCore returned an invalid response.",
            status_code=502,
            code="INVALID_PROVIDER_RESPONSE",
        )

    if response.status_code >= 400 or payload.get("success") is not True:
        error = payload.get("error")
        code = error.get("code", "PROVIDER_ERROR") if isinstance(error, dict) else "PROVIDER_ERROR"
        if code == "NO_TRAINS_FOUND":
            raise RailCoreError(
                "No trains were found for this route and date.",
                status_code=404,
                code=code,
            )

        messages = {
            "MISSING_API_KEY": "RailCore API key is missing.",
            "INVALID_API_KEY": "RailCore API key is invalid or expired.",
            "API_KEY_DISABLED": "RailCore API key is disabled.",
            "API_KEY_EXPIRED": "RailCore API key has expired.",
            "SIGNATURE_INVALID": "This RailCore plan requires request signing that is not configured.",
            "SCOPE_MISSING": "The RailCore API key needs station and journey search scopes.",
            "PLAN_ENDPOINT_DISABLED": "Train search is not enabled for this RailCore plan.",
            "CREDITS_EXHAUSTED": "RailCore monthly API credits are exhausted.",
            "RATE_LIMITED": "RailCore rate limit reached. Please try again later.",
            "UPSTREAM_UNAVAILABLE": "RailCore train data is temporarily unavailable.",
            "UPSTREAM_TIMEOUT": "RailCore train data timed out. Please try again.",
        }
        status_code = response.status_code if 400 <= response.status_code <= 599 else 502
        message = messages.get(
            code,
            "RailCore rejected the train search. Check the API key and plan.",
        )
        raise RailCoreError(message, status_code=status_code, code=code)

    if "data" not in payload or not isinstance(payload["data"], dict):
        raise RailCoreError(
            "RailCore returned an unexpected response.",
            status_code=502,
            code="INVALID_PROVIDER_RESPONSE",
        )

    return payload["data"]


def _resolve_station(query):
    data = _request_data(
        "stations/search",
        {"q": query, "limit": 5},
    )
    results = data.get("results")
    if not isinstance(results, list):
        raise RailCoreError(
            "RailCore returned invalid station search results.",
            status_code=502,
            code="INVALID_PROVIDER_RESPONSE",
        )

    station = next(
        (
            result for result in results
            if isinstance(result, dict)
            and result.get("station_code")
            and result.get("station_name")
        ),
        None,
    )
    if station is None:
        raise RailCoreError(
            f"No railway station was found for {query}. Try a station name or code.",
            status_code=404,
            code="STATION_NOT_FOUND",
        )

    return {
        "code": str(station["station_code"]),
        "name": str(station["station_name"]),
    }


def search_trains(origin, destination, journey_date):
    if not is_valid_journey_date(journey_date):
        raise RailCoreError(
            "Choose a valid journey date that is today or later.",
            status_code=400,
            code="INVALID_JOURNEY_DATE",
        )

    origin_station = _resolve_station(origin)
    destination_station = _resolve_station(destination)
    journey_weekday = WEEKDAY_CODES[date.fromisoformat(journey_date).weekday()]

    try:
        data = _request_data(
            "routes/trains",
            {
                "from": origin_station["code"],
                "to": destination_station["code"],
                "date": journey_date,
                "quota": "GN",
                "match": "city",
            },
        )
    except RailCoreError as error:
        if error.code == "NO_TRAINS_FOUND":
            return {
                "origin": origin_station,
                "destination": destination_station,
                "journey_date": journey_date,
                "trains": [],
            }
        raise

    provider_trains = data.get("trains")
    if not isinstance(provider_trains, list):
        raise RailCoreError(
            "RailCore returned invalid train search results.",
            status_code=502,
            code="INVALID_PROVIDER_RESPONSE",
        )

    trains = []
    for train in provider_trains:
        if not isinstance(train, dict):
            continue
        running_days = train.get("running_days")
        if isinstance(running_days, list):
            provider_weekdays = {
                str(day).strip().upper()[:3]
                for day in running_days
                if isinstance(day, str)
            }
            known_weekdays = provider_weekdays & set(WEEKDAY_CODES)
            if known_weekdays and journey_weekday not in known_weekdays:
                continue

        availability = train.get("availability_summary")
        trains.append({
            "train_number": str(train.get("train_number") or ""),
            "train_name": str(
                train.get("extended_train_name")
                or train.get("train_name")
                or "Train name unavailable"
            ),
            "from_station_code": str(train.get("from_station_code") or ""),
            "from_station_name": str(train.get("from_station_name") or ""),
            "to_station_code": str(train.get("to_station_code") or ""),
            "to_station_name": str(train.get("to_station_name") or ""),
            "departure_time": train.get("departure_time"),
            "arrival_time": train.get("arrival_time"),
            "duration_minutes": train.get("duration_minutes"),
            "distance_km": train.get("distance_km"),
            "classes": train.get("classes") if isinstance(train.get("classes"), list) else [],
            "running_days": (
                running_days
                if isinstance(running_days, list)
                else []
            ),
            "availability_summary": (
                [
                    item for item in availability
                    if isinstance(item, dict)
                ]
                if isinstance(availability, list)
                else []
            ),
        })

    return {
        "origin": origin_station,
        "destination": destination_station,
        "journey_date": journey_date,
        "matched_by": data.get("matched_by"),
        "trains": trains,
    }


def is_valid_journey_date(value):
    try:
        parsed_date = date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return parsed_date.isoformat() == value and parsed_date >= date.today()
