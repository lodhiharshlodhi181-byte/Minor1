import os
import re
from pathlib import Path

import requests
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=env_path)
API_KEY = os.getenv("AVIATIONSTACK_API_KEY")
API_BASE_URL = "https://api.aviationstack.com/v1"
CITY_AIRPORT_CODES = {
    "agra": "AGR",
    "ahmedabad": "AMD",
    "amritsar": "ATQ",
    "bangkok": "BKK",
    "bengaluru": "BLR",
    "bhopal": "BHO",
    "bhubaneswar": "BBI",
    "chandigarh": "IXC",
    "chennai": "MAA",
    "coimbatore": "CJB",
    "colombo": "CMB",
    "dehradun": "DED",
    "delhi": "DEL",
    "doha": "DOH",
    "dubai": "DXB",
    "goa": "GOI",
    "guwahati": "GAU",
    "hyderabad": "HYD",
    "indore": "IDR",
    "jaipur": "JAI",
    "jammu": "IXJ",
    "kathmandu": "KTM",
    "kochi": "COK",
    "kolkata": "CCU",
    "kuala lumpur": "KUL",
    "lucknow": "LKO",
    "london": "LHR",
    "madurai": "IXM",
    "mangalore": "IXE",
    "mumbai": "BOM",
    "nagpur": "NAG",
    "new delhi": "DEL",
    "paris": "CDG",
    "patna": "PAT",
    "pune": "PNQ",
    "raipur": "RPR",
    "ranchi": "IXR",
    "singapore": "SIN",
    "srinagar": "SXR",
    "surat": "STV",
    "sydney": "SYD",
    "thiruvananthapuram": "TRV",
    "tiruchirappalli": "TRZ",
    "tokyo": "HND",
    "udaipur": "UDR",
    "varanasi": "VNS",
    "visakhapatnam": "VTZ",
}


class FlightSearchError(Exception):
    pass


def _request_data(endpoint, params):
    if not API_KEY:
        raise FlightSearchError("AVIATIONSTACK_API_KEY is not configured.")

    try:
        response = requests.get(
            f"{API_BASE_URL}/{endpoint}",
            params={"access_key": API_KEY, **params},
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as error:
        status = getattr(error.response, "status_code", None)
        if status:
            raise FlightSearchError(
                f"The flight provider returned HTTP {status}. Check the API key and plan."
            ) from error
        raise FlightSearchError(
            "The flight provider is unavailable. Please try again later."
        ) from error
    except ValueError as error:
        raise FlightSearchError(
            "The flight provider returned an invalid response."
        ) from error

    if not isinstance(data, dict):
        raise FlightSearchError("The flight provider returned an invalid response.")

    provider_error = data.get("error")
    if provider_error:
        details = (
            provider_error.get("info")
            or provider_error.get("message")
            if isinstance(provider_error, dict)
            else None
        )
        message = str(details) if details else "The provider rejected the request."
        raise FlightSearchError(f"Flight provider error: {message}")

    return data


def _resolve_airport_code(location):
    location = location.strip()
    if re.fullmatch(r"[A-Za-z]{3}", location):
        return location.upper()
    known_code = CITY_AIRPORT_CODES.get(location.casefold())
    if known_code:
        return known_code

    data = _request_data(
        "airports",
        {"search": location, "limit": 10},
    )
    airports = data.get("data")
    if not isinstance(airports, list):
        raise FlightSearchError("The flight provider returned invalid airport data.")

    candidates = [
        airport for airport in airports
        if isinstance(airport, dict) and airport.get("iata_code")
    ]
    if not candidates:
        raise FlightSearchError(
            f"No airport could be found for {location}. Try its 3-letter IATA code."
        )

    search_term = location.casefold()

    def match_rank(airport):
        city = str(airport.get("city_name") or "").casefold()
        name = str(airport.get("airport_name") or "").casefold()
        if city == search_term or name == search_term:
            return 0
        if search_term in city or search_term in name:
            return 1
        return 2

    candidates.sort(key=match_rank)
    return str(candidates[0]["iata_code"]).upper()


def search_flights(origin, destination):
    departure_code = _resolve_airport_code(origin)
    arrival_code = _resolve_airport_code(destination)
    data = _request_data(
        "flights",
        {
            "dep_iata": departure_code,
            "arr_iata": arrival_code,
            "limit": 5,
        },
    )
    flights = data.get("data")
    if not isinstance(flights, list):
        raise FlightSearchError("The flight provider returned invalid flight data.")

    results = []
    for flight in flights:
        if not isinstance(flight, dict):
            continue
        airline = flight.get("airline") or {}
        flight_info = flight.get("flight") or {}
        departure = flight.get("departure") or {}
        arrival = flight.get("arrival") or {}
        results.append({
            "airline": airline.get("name") or "Airline not listed",
            "flight_number": flight_info.get("iata") or flight_info.get("number") or "",
            "departure_airport": departure.get("airport") or "Airport not listed",
            "departure_iata": departure.get("iata") or departure_code,
            "departure_time": departure.get("scheduled") or departure.get("estimated"),
            "arrival_airport": arrival.get("airport") or "Airport not listed",
            "arrival_iata": arrival.get("iata") or arrival_code,
            "arrival_time": arrival.get("scheduled") or arrival.get("estimated"),
            "status": flight.get("flight_status") or "Status unavailable",
        })

    return results
