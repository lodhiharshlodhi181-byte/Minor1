import hashlib
import json
import math
import time
import requests
import json
from datetime import date

from django.http import JsonResponse
from django.views.decorators.http import require_POST
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib.auth.hashers import make_password, check_password
from django.views.decorators.http import require_GET, require_POST
from .destination_data import destination_candidates
from .models import (
    DestinationPlace,
    Hotel,
    HotelOffer,
    User,
    Place,
    SavedItinerary,
)


class CityNotFoundError(Exception):
    pass


def landing(request):
    return render(request, 'landing.html')

def explore(request):
    return render(request, 'explore.html')

def signup(request):
     if request.method == 'POST':
        full_name = request.POST.get('full_name')
        contact_no = request.POST.get('contact_no')
        email = request.POST.get('email')
        username = request.POST.get('username')
        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')

        if password != confirm_password:
            return render(request, 'signup.html', {
                'error': 'Passwords do not match!'
            })

        if User.objects.filter(username=username).exists():
            return render(request, 'signup.html', {
                'error': 'Username already exists!'
            })

        if User.objects.filter(email=email).exists():
            return render(request, 'signup.html', {
                'error': 'Email already registered!'
            })

        User.objects.create(
            full_name=full_name,
            contact_no=contact_no,
            email=email,
            username=username,
            password=make_password(password)
        )

        return redirect('login')

     return render(request, 'signup.html')


def login(request):
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        if not username or not password:
            return render(request, 'login.html', {
                'error': 'Please enter username and password!'
            })

        try:
            user = User.objects.get(username=username)

            if check_password(password, user.password):
                request.session.cycle_key()
                request.session['travelmate_user_id'] = user.pk
                request.session['travelmate_user_name'] = user.full_name or user.username
                saved_itinerary = SavedItinerary.objects.filter(
                    user=user
                ).first()
                if saved_itinerary:
                    return redirect(
                        f"/itinerary/?saved_id={saved_itinerary.pk}&show_summary=1"
                    )
                return redirect('dashboard')

            return render(request, 'login.html', {
                'error': 'Incorrect password!'
            })

        except User.DoesNotExist:
            return render(request, 'login.html', {
                'error': 'Username does not exist!'
            })

    return render(request, 'login.html')


def profile(request):
    user = _session_user(request)
    if user is None:
        return redirect('login')

    return render(request, 'profile.html', {
        'profile_user': user,
        'saved_itineraries': user.saved_itineraries.all(),
    })


def logout(request):
    request.session.flush()
    return redirect('login')


def _session_user(request):
    user_id = request.session.get("travelmate_user_id")
    if user_id is None:
        return None
    try:
        return User.objects.get(pk=user_id)
    except User.DoesNotExist:
        request.session.flush()
        return None


@require_POST
def save_itinerary(request):
    user = _session_user(request)
    if user is None:
        return JsonResponse({"error": "Log in to save your itinerary."}, status=401)

    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "The itinerary data is not valid JSON."}, status=400)

    if not isinstance(payload, dict) or not isinstance(payload.get("places"), list):
        return JsonResponse(
            {"error": "The itinerary must include a list of places."},
            status=400,
        )

    itinerary_id = payload.pop("savedItineraryId", None)
    if itinerary_id is not None:
        try:
            itinerary_id = int(itinerary_id)
        except (TypeError, ValueError):
            return JsonResponse({"error": "Invalid saved itinerary ID."}, status=400)
        itinerary = get_object_or_404(
            SavedItinerary,
            pk=itinerary_id,
            user=user,
        )
        itinerary.destination = str(payload.get("destination", ""))[:120]
        itinerary.plan = payload
        itinerary.save(update_fields=["destination", "plan", "updated_at"])
    else:
        itinerary = SavedItinerary.objects.create(
            user=user,
            destination=str(payload.get("destination", ""))[:120],
            plan=payload,
        )

    request.session["travelmate_last_itinerary_id"] = itinerary.pk
    return JsonResponse({"id": itinerary.pk, "message": "Itinerary saved."})


@require_GET
def search_places(request):
    destination = request.GET.get("destination", "").strip()
    category = request.GET.get("category", "").strip()

    if not destination:
        return JsonResponse({
            "places": [],
            "message": "Please enter a destination."
        })

    places = Place.objects.filter(
        city__icontains=destination
    )

    if category:
        places = places.filter(category__iexact=category)

    places = places.order_by("-popularity_score")

    data = [
        {
            "place_name": p.place_name,
            "city": p.city,
            "category": p.category,
            "popularity_score": p.popularity_score,
            "entry_fee": p.entry_fee,
            "latitude": p.latitude,
            "longitude": p.longitude,
            "opening_time": p.opening_time.isoformat() if p.opening_time else None,
            "closing_time": p.closing_time.isoformat() if p.closing_time else None
        }
        for p in places
    ]

    return JsonResponse({"places": data})


def _destination_places_for(destination):
    candidates = destination_candidates(destination)
    if not candidates:
        return []

    destination_filter = Q()
    for candidate in candidates:
        destination_filter |= Q(destination__iexact=candidate)

    places = DestinationPlace.objects.filter(
        destination_filter
    ).order_by("-rating", "-review_count", "place_name")
    results = []
    seen_names = set()
    for place in places:
        place_key = place.place_name.casefold()
        if place_key in seen_names:
            continue
        seen_names.add(place_key)
        results.append({
            "place_name": place.place_name,
            "destination": place.destination,
            "category": place.category,
            "rating": float(place.rating) if place.rating is not None else None,
            "review_count": place.review_count,
            "image_url": place.image_url,
        })
    return results


def _provider_json(url):
    request = Request(
        url,
        headers={"User-Agent": settings.TRAVELMATE_GEO_USER_AGENT},
    )
    with urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def _geocode_city(city):
    provider_url = settings.TRAVELMATE_GEOCODING_URL
    cache_key = "travelmate:geocode:" + hashlib.sha256(
        f"{provider_url}:{city.casefold()}".encode("utf-8")
    ).hexdigest()
    coordinates = cache.get(cache_key)
    if coordinates is not None:
        return coordinates

    while not cache.add("travelmate:geocode:provider_slot", True, timeout=1):
        time.sleep(0.1)

    url = f"{provider_url}?{urlencode({'q': city, 'format': 'jsonv2', 'limit': 1})}"
    results = _provider_json(url)
    if not results:
        raise CityNotFoundError(
            f"Could not find the city “{city}”. Check the spelling."
        )

    coordinates = {
        "latitude": float(results[0]["lat"]),
        "longitude": float(results[0]["lon"]),
    }
    if not (
        math.isfinite(coordinates["latitude"])
        and math.isfinite(coordinates["longitude"])
        and -90 <= coordinates["latitude"] <= 90
        and -180 <= coordinates["longitude"] <= 180
    ):
        raise ValueError("The geocoding provider returned invalid coordinates.")
    cache.set(cache_key, coordinates, 60 * 60 * 24)
    return coordinates


@require_GET
def route_distance(request):
    starting_city = request.GET.get("starting_city", "").strip()
    destination_city = request.GET.get("destination_city", "").strip()
    mode = request.GET.get("mode", "").strip()

    if not starting_city or not destination_city:
        return JsonResponse(
            {"error": "Enter both a starting city and a destination city."},
            status=400,
        )
    if mode not in {"Bus", "Cab", "Train", "Flight"}:
        return JsonResponse({"error": "Choose a valid transport mode."}, status=400)
    if len(starting_city) > 120 or len(destination_city) > 120:
        return JsonResponse({"error": "City names must be 120 characters or fewer."}, status=400)

    try:
        origin = _geocode_city(starting_city)
        destination = _geocode_city(destination_city)
        lat1 = math.radians(origin["latitude"])
        lat2 = math.radians(destination["latitude"])
        delta_lat = lat2 - lat1
        delta_lon = math.radians(
            destination["longitude"] - origin["longitude"]
        )
        haversine = (
            math.sin(delta_lat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
        )
        haversine = min(1, max(0, haversine))
        direct_distance = round(
            6371 * 2 * math.atan2(math.sqrt(haversine), math.sqrt(1 - haversine)),
            1,
        )

        if mode in {"Train", "Flight"}:
            distance = direct_distance
            distance_type = "approx. direct distance"
        else:
            routing_url = settings.TRAVELMATE_ROUTING_URL.rstrip("/")
            coordinates = (
                f"{origin['longitude']},{origin['latitude']};"
                f"{destination['longitude']},{destination['latitude']}"
            )
            cache_key = "travelmate:route:" + hashlib.sha256(
                f"{routing_url}:{coordinates}".encode("utf-8")
            ).hexdigest()
            distance = cache.get(cache_key)
            if distance is None:
                route_data = _provider_json(
                    f"{routing_url}/{coordinates}?{urlencode({'overview': 'false'})}"
                )
                routes = route_data.get("routes", [])
                if route_data.get("code") != "Ok" or not routes:
                    return JsonResponse(
                        {"error": "No road route was found between these cities."},
                        status=404,
                    )
                distance = round(float(routes[0]["distance"]) / 1000, 1)
                if not math.isfinite(distance) or distance < 0:
                    raise ValueError("The routing provider returned an invalid distance.")
                cache.set(cache_key, distance, 60 * 60 * 24)
            distance_type = "road distance"
    except CityNotFoundError as error:
        return JsonResponse({"error": str(error)}, status=404)
    except (
        HTTPError,
        URLError,
        TimeoutError,
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
        KeyError,
        TypeError,
        ValueError,
    ):
        return JsonResponse(
            {"error": "Distance providers are unavailable right now. Please try again later."},
            status=502,
        )

    return JsonResponse({
        "mode": mode,
        "distance_km": distance,
        "distance_type": distance_type,
        "providers": {
            "geocoding": settings.TRAVELMATE_GEOCODING_URL,
            "routing": (
                settings.TRAVELMATE_ROUTING_URL
                if mode in {"Bus", "Cab"}
                else None
            ),
        },
    })


def dashboard(request):
    user = _session_user(request)
    saved_itineraries = (
        SavedItinerary.objects.filter(user=user)
        if user is not None
        else SavedItinerary.objects.none()
    )
    return render(request, 'dashboard.html', {
        'saved_itineraries': saved_itineraries,
    })


def what_if(request):
    user = _session_user(request)
    latest = (
        SavedItinerary.objects.filter(user=user).first()
        if user is not None
        else None
    )
    latest_plan = None
    if latest:
        latest_plan = {**latest.plan, "savedItineraryId": latest.pk}
    return render(request, 'dashboard.html', {
        'is_what_if': True,
        'latest_saved_plan': latest_plan,
    })


def plantrip(request):
    return render(request, 'plantrip.html')

@require_POST
def generate_ai_trips(request):

    try:
        data = json.loads(request.body)

        destination = data.get("destination")
        budget = data.get("budget")
        start_date = data.get("start_date")
        end_date = data.get("end_date")
        persons = data.get("persons")

        if not all([
            destination, budget, start_date,
            end_date, persons
        ]):
            return JsonResponse({
                "error": "All fields are required"
            }, status=400)

        # Your n8n Webhook URL
        n8n_url = "https://hharsh.app.n8n.cloud/webhook-test/generate-trips"

        payload = {
            "destination": destination,
            "budget": budget,
            "start_date": start_date,
            "end_date": end_date,
            "persons": persons
        }

        response = requests.post(
            n8n_url,
            json=payload,
            timeout=120
        )

        response.raise_for_status()

        return JsonResponse(response.json())

    except requests.RequestException as e:
        return JsonResponse({
            "error": "Could not connect to n8n",
            "details": str(e)
        }, status=503)

    except (ValueError, TypeError):
        return JsonResponse({
            "error": "Invalid input data"
        }, status=400)


def itinerary(request):
    saved_plan = None
    saved_id = request.GET.get("saved_id")
    user = _session_user(request)
    if saved_id and user is not None:
        saved = get_object_or_404(SavedItinerary, pk=saved_id, user=user)
        saved_plan = {**saved.plan, "savedItineraryId": saved.pk}
    return render(request, 'Itinerary.html', {
        'saved_plan': saved_plan,
    })


@require_GET
def search_hotels(request):
    city = request.GET.get("city", "").strip()

    if not city:
        return JsonResponse({"error": "Enter a city to search hotels."}, status=400)
    if len(city) > 120:
        return JsonResponse({"error": "City must be 120 characters or fewer."}, status=400)

    hotels = list(
        Hotel.objects.filter(city__iexact=city).order_by("rank", "name")[:10]
    )
    if not hotels:
        return JsonResponse({
            "hotels": [],
            "message": f"No hotel data is available for {city}.",
        })

    offers_by_hotel = {hotel.pk: [] for hotel in hotels}
    for offer in HotelOffer.objects.filter(
        hotel_id__in=offers_by_hotel,
        url__istartswith="https://",
    ).values(
        "hotel_id",
        "provider",
        "url",
        "price_per_night",
        "check_in",
        "check_out",
    ):
        offers_by_hotel[offer["hotel_id"]].append(offer)

    results = []
    for hotel in hotels:
        offers = sorted(
            offers_by_hotel[hotel.pk],
            key=lambda offer: (
                offer["price_per_night"] is None,
                offer["price_per_night"] or 0,
                offer["check_in"] or date.max,
                offer["provider"].casefold(),
            ),
        )[:3]
        results.append({
            "name": hotel.name,
            "city": hotel.city,
            "rank": hotel.rank,
            "offers": [
                {
                    "provider": offer["provider"],
                    "url": offer["url"],
                    "price_per_night": (
                        format(offer["price_per_night"], "f")
                        if offer["price_per_night"] is not None
                        else None
                    ),
                    "check_in": (
                        offer["check_in"].isoformat()
                        if offer["check_in"]
                        else None
                    ),
                    "check_out": (
                        offer["check_out"].isoformat()
                        if offer["check_out"]
                        else None
                    ),
                }
                for offer in offers
            ],
        })

    return JsonResponse({
        "hotels": results,
        "message": f"Showing the top {len(results)} hotel(s) in {city}.",
    })
import json
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from .Agent.agent_executor import generate_trip_plan
from .Agent.flight_tool import FlightSearchError, search_flights
from .Agent.train_agent import RailCoreError, is_valid_journey_date, search_trains


@require_GET
def search_flight_options(request):
    origin = request.GET.get("origin", "").strip()
    destination = request.GET.get("destination", "").strip()

    if not origin or not destination:
        return JsonResponse(
            {"error": "Enter both starting and destination cities."},
            status=400,
        )
    if len(origin) > 120 or len(destination) > 120:
        return JsonResponse(
            {"error": "City names must be 120 characters or fewer."},
            status=400,
        )

    try:
        flights = search_flights(origin, destination)
    except FlightSearchError as error:
        return JsonResponse({"error": str(error)}, status=502)

    return JsonResponse({
        "flights": flights,
        "message": (
            f"Found {len(flights)} route flight(s)."
            if flights
            else "No live flights were found for this route."
        ),
    })


@require_GET
def search_train_options(request):
    origin = request.GET.get("origin", "").strip()
    destination = request.GET.get("destination", "").strip()
    journey_date = request.GET.get("date", "").strip()

    if not origin or not destination:
        return JsonResponse(
            {"error": "Enter both starting and destination cities."},
            status=400,
        )
    if len(origin) > 120 or len(destination) > 120:
        return JsonResponse(
            {"error": "City names must be 120 characters or fewer."},
            status=400,
        )
    if origin.casefold() == destination.casefold():
        return JsonResponse(
            {"error": "Starting and destination cities must be different."},
            status=400,
        )
    if not is_valid_journey_date(journey_date):
        return JsonResponse(
            {"error": "Choose a valid journey date that is today or later."},
            status=400,
        )

    try:
        result = search_trains(origin, destination, journey_date)
    except RailCoreError as error:
        return JsonResponse(
            {"error": str(error), "code": error.code},
            status=error.status_code,
        )

    trains = result["trains"]
    return JsonResponse({
        **result,
        "message": (
            f"Found {len(trains)} train(s) for {origin} to {destination}."
            if trains
            else f"No RailCore trains were found for {origin} to {destination} on {journey_date}."
        ),
    })


@require_POST
def ai_travel_chat(request):
    try:
        data = json.loads(request.body)
        user_message = data.get("message", "").strip()

        if not user_message:
            return JsonResponse({"error": "Message empty hai"}, status=400)

        user_id = request.session.get("travelmate_user_id", "guest")
        ai_reply = generate_trip_plan(user_message, thread_id=f"chat_user_{user_id}")
        return JsonResponse({"reply": ai_reply})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def plantrip(request):
    return render(request, "plantrip.html")


@require_POST
def generate_ai_trip(request):
    try:
        data = json.loads(request.body)

        destination = data.get("destination", "").strip()
        people = data.get("people", 2)
        start_date = data.get("startDate", "")
        end_date = data.get("endDate", "")
        budget = data.get("budget", "")
        travel_style = data.get("travelStyle", "balanced")
        transport = data.get("transport", "public")
        categories = ", ".join(data.get("categories", []))

        if not destination:
            return JsonResponse({"status": "error", "message": "Please enter a destination."}, status=400)

        user_query = (
            f"Plan a detailed trip to {destination} from {start_date} to {end_date} "
            f"for {people} people with a total budget of ₹{budget}. "
            f"Travel style: {travel_style}, Transport: {transport}, "
            f"Preferred places: {categories or 'All popular spots'}."
        )

        destination_places = _destination_places_for(destination)

        if destination_places:
            planner_places = [
                {
                    "place_name": place["place_name"],
                    "category": place["category"],
                    "rating": place["rating"],
                    "review_count": place["review_count"],
                }
                for place in destination_places
            ]
            user_query += (
                "\n\nHARD CONSTRAINT: Use only places in this local destination "
                "database list for sightseeing stops, attractions, and alternatives. "
                "Do not invent, substitute, or recommend any place outside this "
                "list. If the list does not contain enough places for the trip, say "
                "so instead of adding unsourced places. Use each selected place's "
                "exact place_name verbatim so the matching image from this same "
                "database record can be shown beside it. Do not invent ratings or "
                "review counts:\n"
                + json.dumps(planner_places, ensure_ascii=False)
            )
        else:
            user_query += (
                "\n\nNo matching destination places were found in the local "
                "database. Do not claim that recommendations came from that data."
            )

        user_id = request.session.get("travelmate_user_id", "guest")
        thread_id = f"travelmate_user_{user_id}"

        plan_text = generate_trip_plan(user_query, thread_id=thread_id)
        return JsonResponse({
            "status": "success",
            "itinerary": plan_text,
            "places": destination_places,
        })

    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)
