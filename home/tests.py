from django.test import TestCase
from django.contrib.auth.hashers import make_password
import json
from unittest.mock import Mock, patch

from .models import (
    DestinationPlace,
    Hotel,
    HotelOffer,
    User,
    SavedItinerary,
)
from .Agent.flight_tool import search_flights
from .Agent.train_agent import RailCoreError, search_trains


class ProfileViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            full_name="Test Traveler",
            contact_no="9876543210",
            email="traveler@example.com",
            username="testtraveler",
            password=make_password("test-password"),
        )

    def test_profile_requires_login(self):
        response = self.client.get("/profile/")

        self.assertRedirects(response, "/login/")

    def test_login_shows_signup_details_on_profile(self):
        login_response = self.client.post(
            "/login/",
            {"username": "testtraveler", "password": "test-password"},
        )

        self.assertRedirects(login_response, "/dashboard/")

        response = self.client.get("/profile/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test Traveler")
        self.assertContains(response, "traveler@example.com")
        self.assertContains(response, "9876543210")
        self.assertContains(response, "testtraveler")
        self.assertContains(response, '<span class="app-navbar-account-name">Test Traveler</span>')
        self.assertContains(response, 'href="/logout/"')
        self.assertNotIn("Logout", response.content.partition(b"</nav>")[0].decode())
        self.assertNotContains(response, self.user.password)

    def test_profile_lists_only_the_current_users_saved_itineraries(self):
        other_user = User.objects.create(
            full_name="Other Traveler",
            contact_no="1234567890",
            email="other@example.com",
            username="othertraveler",
            password=make_password("other-password"),
        )
        SavedItinerary.objects.create(
            user=self.user,
            destination="Bhopal",
            plan={"days": 2, "places": [{"place_name": "Upper Lake"}]},
        )
        SavedItinerary.objects.create(
            user=other_user,
            destination="Indore",
            plan={"days": 1, "places": []},
        )
        session = self.client.session
        session["travelmate_user_id"] = self.user.pk
        session.save()

        response = self.client.get("/profile/")

        self.assertContains(response, "Saved itineraries")
        self.assertContains(response, "Bhopal")
        self.assertContains(response, "1 selected place(s)")
        self.assertNotContains(response, "Indore")

    def test_logout_clears_session(self):
        self.client.post(
            "/login/",
            {"username": "testtraveler", "password": "test-password"},
        )

        response = self.client.get("/logout/")

        self.assertRedirects(response, "/login/")
        self.assertNotIn("travelmate_user_id", self.client.session)

    def test_login_opens_latest_saved_itinerary(self):
        itinerary = SavedItinerary.objects.create(
            user=self.user,
            destination="Bhopal",
            plan={"destination": "Bhopal", "days": 2, "places": []},
        )

        response = self.client.post(
            "/login/",
            {"username": "testtraveler", "password": "test-password"},
        )

        self.assertRedirects(
            response,
            f"/itinerary/?saved_id={itinerary.pk}&show_summary=1",
        )

    def test_saved_itinerary_is_owned_and_updated(self):
        session = self.client.session
        session["travelmate_user_id"] = self.user.pk
        session.save()
        plan = {"destination": "Indore", "days": 3, "places": []}

        response = self.client.post(
            "/itinerary/save/",
            data=json.dumps(plan),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        itinerary_id = response.json()["id"]
        saved = SavedItinerary.objects.get(pk=itinerary_id, user=self.user)
        self.assertEqual(saved.plan["destination"], "Indore")

        plan["days"] = 4
        plan["savedItineraryId"] = itinerary_id
        response = self.client.post(
            "/itinerary/save/",
            data=json.dumps(plan),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(SavedItinerary.objects.filter(user=self.user).count(), 1)
        saved.refresh_from_db()
        self.assertEqual(saved.plan["days"], 4)

    def test_saved_itinerary_page_loads_only_the_owners_plan(self):
        itinerary = SavedItinerary.objects.create(
            user=self.user,
            destination="Bhopal",
            plan={"destination": "Bhopal", "days": 2, "places": []},
        )
        session = self.client.session
        session["travelmate_user_id"] = self.user.pk
        session.save()

        response = self.client.get(
            f"/itinerary/?saved_id={itinerary.pk}&show_summary=1"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '"savedItineraryId":')
        self.assertContains(response, '"destination": "Bhopal"')

    def test_saving_itinerary_requires_login(self):
        response = self.client.post(
            "/itinerary/save/",
            data=json.dumps({"destination": "Bhopal", "places": []}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 401)

    def test_dashboard_only_lists_current_users_itineraries(self):
        other_user = User.objects.create(
            full_name="Other Traveler",
            contact_no="1234567890",
            email="other@example.com",
            username="othertraveler",
            password=make_password("other-password"),
        )
        SavedItinerary.objects.create(
            user=self.user,
            destination="Bhopal",
            plan={"days": 2, "places": []},
        )
        SavedItinerary.objects.create(
            user=other_user,
            destination="Indore",
            plan={"days": 1, "places": []},
        )
        session = self.client.session
        session["travelmate_user_id"] = self.user.pk
        session.save()

        response = self.client.get("/dashboard/")

        self.assertContains(response, "Bhopal")
        self.assertNotContains(response, "Indore")


class PlanTripPageTests(TestCase):
    def test_plan_trip_page_renders_trip_form(self):
        response = self.client.get("/plantrip/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Plan your trip")
        self.assertContains(response, 'id="tripForm"')
        self.assertContains(response, 'id="generateBtn"')


class PlanTripDestinationDataTests(TestCase):
    def test_ai_plan_uses_matching_places_and_returns_their_image_links(self):
        DestinationPlace.objects.create(
            source_row=8,
            destination="Varanasi",
            place_name="Kashi Vishwanath Temple",
            rating="4.8",
            category="Religious Sites",
            review_count=1200,
            image_url="https://images.example.com/kashi.jpg",
        )

        with patch(
            "home.views.generate_trip_plan",
            return_value="Trip plan",
        ) as planner:
            response = self.client.post(
                "/api/generate-trip/",
                data=json.dumps({
                    "destination": "Varanasi, India",
                    "startDate": "2026-12-01",
                    "endDate": "2026-12-03",
                    "people": 2,
                    "budget": 20000,
                    "categories": ["Culture"],
                }),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json()["places"][0]["place_name"],
            "Kashi Vishwanath Temple",
        )
        self.assertEqual(
            response.json()["places"][0]["image_url"],
            "https://images.example.com/kashi.jpg",
        )
        self.assertIn("Kashi Vishwanath Temple", planner.call_args.args[0])
        self.assertIn("HARD CONSTRAINT", planner.call_args.args[0])
        self.assertIn("Do not invent, substitute", planner.call_args.args[0])
        self.assertIn("exact place_name verbatim", planner.call_args.args[0])


class BookingsPageTests(TestCase):
    def test_navbar_bookings_opens_hotel_transport_and_budget_sections(self):
        response = self.client.get("/itinerary/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<title>TravelMate - Bookings</title>")
        self.assertContains(response, '<h1 class="page-title">Bookings</h1>')
        self.assertContains(response, '<header class="app-navbar">')
        self.assertContains(response, 'aria-label="Main navigation"')
        self.assertContains(response, 'class="app-navbar-account" href="/login/"')
        self.assertContains(response, "Sign Up")
        self.assertContains(response, 'title="Bookings"')
        self.assertContains(response, 'href="/itinerary/?section=hotels">Hotels</a>')
        self.assertContains(response, 'href="/itinerary/?section=transport">Transport</a>')
        self.assertContains(response, "Hotel Recommendation")
        self.assertContains(response, "Transport Suggestion")
        self.assertContains(response, "Budget Summary")
        self.assertContains(response, 'id="saveItineraryBtn"')

    def test_dashboard_links_to_trip_planning_and_bookings_without_explore(self):
        response = self.client.get("/dashboard/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Plan Your Trip")
        self.assertContains(response, 'href="/plantrip/">Start Planning</a>')
        self.assertContains(response, "Bookings")
        self.assertContains(response, 'href="/itinerary/">Open Bookings</a>')
        self.assertNotContains(response, 'href="/explore/"')

    def test_route_calculation_has_no_manual_button_or_explanatory_paragraph(self):
        response = self.client.get("/itinerary/")

        self.assertNotContains(response, 'id="calculateRouteBtn"')
        self.assertNotContains(response, "Road distance is used for bus and cab estimates.")
        self.assertContains(response, 'id="routeStatus" class="visually-hidden"')

    def test_primary_pages_share_the_top_navigation(self):
        for path in ("/dashboard/", "/plantrip/", "/itinerary/"):
            with self.subTest(path=path):
                response = self.client.get(path)

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, '<header class="app-navbar">')
                self.assertNotContains(response, 'title="Explore"')


class FlightSearchViewTests(TestCase):
    def test_bookings_exposes_flight_agent_results(self):
        response = self.client.get("/itinerary/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="flightSearchPanel"')
        self.assertContains(response, "Flight Agent results")
        self.assertContains(response, "/api/flights/")

    def test_flight_search_returns_route_results_from_flight_agent(self):
        flights = [{
            "airline": "Example Air",
            "flight_number": "EA123",
            "departure_airport": "Bhopal",
            "departure_iata": "BHO",
            "departure_time": "2026-12-10T09:00:00+00:00",
            "arrival_airport": "Delhi",
            "arrival_iata": "DEL",
            "arrival_time": "2026-12-10T10:30:00+00:00",
            "status": "active",
        }]
        with patch("home.views.search_flights", return_value=flights) as search:
            response = self.client.get(
                "/api/flights/",
                {"origin": "Bhopal", "destination": "Delhi"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["flights"], flights)
        search.assert_called_once_with("Bhopal", "Delhi")

    def test_flight_search_requires_both_cities(self):
        response = self.client.get("/api/flights/", {"origin": "Bhopal"})

        self.assertEqual(response.status_code, 400)

    def test_flight_tool_resolves_cities_and_searches_route_iata_codes(self):
        def provider_response(data):
            response = Mock()
            response.json.return_value = data
            response.raise_for_status.return_value = None
            return response

        responses = [provider_response({
                "data": [{
                    "airline": {"name": "Example Air"},
                    "flight": {"iata": "EA123"},
                    "departure": {
                        "airport": "Bhopal Airport",
                        "iata": "BHO",
                        "scheduled": "2026-12-10T09:00:00+00:00",
                    },
                    "arrival": {
                        "airport": "Delhi Airport",
                        "iata": "DEL",
                        "scheduled": "2026-12-10T10:30:00+00:00",
                    },
                    "flight_status": "active",
                }],
            })]
        with (
            patch("home.Agent.flight_tool.API_KEY", "test-key"),
            patch("home.Agent.flight_tool.requests.get", side_effect=responses) as get,
        ):
            flights = search_flights("Bhopal", "Delhi")

        self.assertEqual(len(flights), 1)
        self.assertEqual(flights[0]["flight_number"], "EA123")
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.kwargs["params"]["dep_iata"], "BHO")
        self.assertEqual(get.call_args.kwargs["params"]["arr_iata"], "DEL")


class TrainSearchViewTests(TestCase):
    def test_bookings_exposes_train_agent_and_journey_date(self):
        response = self.client.get("/itinerary/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="trainSearchPanel"')
        self.assertContains(response, "🚆 Going trains")
        self.assertContains(response, "Search going trains")
        self.assertContains(response, "Search return trains")
        self.assertLess(
            response.content.index(b"Going trains"),
            response.content.index(b"Return trains"),
        )
        self.assertNotContains(response, "RailCore Train Agent results")
        self.assertNotContains(response, "Travel preference")
        self.assertContains(response, "Fare (${classCode}):")
        self.assertNotContains(response, "RailCore fare (")
        self.assertNotContains(response, "Search Indian Railways trains serving your route")
        self.assertContains(response, 'id="trainDate"')
        self.assertContains(response, 'id="includeReturnJourney"')
        self.assertContains(response, 'id="returnTrainDate"')
        self.assertContains(response, "/api/trains/")
        self.assertContains(response, 'data-class-code="3A"')
        self.assertContains(response, "https://www.irctc.co.in/nget/train-search")

    def test_train_search_returns_railcore_route_results(self):
        result = {
            "origin": {"code": "BHO", "name": "Bhopal Junction"},
            "destination": {"code": "NDLS", "name": "New Delhi"},
            "journey_date": "2099-01-02",
            "trains": [{"train_number": "12345", "train_name": "Example Express"}],
        }
        with patch("home.views.search_trains", return_value=result) as search:
            response = self.client.get(
                "/api/trains/",
                {
                    "origin": "Bhopal",
                    "destination": "Delhi",
                    "date": "2099-01-02",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["trains"], result["trains"])
        self.assertIn("Found 1 train", response.json()["message"])
        search.assert_called_once_with("Bhopal", "Delhi", "2099-01-02")

    def test_train_search_requires_route_and_future_or_current_date(self):
        missing_date = self.client.get(
            "/api/trains/",
            {"origin": "Bhopal", "destination": "Delhi"},
        )
        past_date = self.client.get(
            "/api/trains/",
            {
                "origin": "Bhopal",
                "destination": "Delhi",
                "date": "2000-01-01",
            },
        )

        self.assertEqual(missing_date.status_code, 400)
        self.assertEqual(past_date.status_code, 400)

    def test_train_search_surfaces_railcore_configuration_errors(self):
        with patch(
            "home.views.search_trains",
            side_effect=RailCoreError("RailCore key needs journey scope.", 403, "SCOPE_MISSING"),
        ):
            response = self.client.get(
                "/api/trains/",
                {
                    "origin": "Bhopal",
                    "destination": "Delhi",
                    "date": "2099-01-02",
                },
            )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "SCOPE_MISSING")

    def test_train_agent_resolves_station_codes_and_searches_route(self):
        def provider_response(data, status_code=200):
            response = Mock()
            response.status_code = status_code
            response.json.return_value = data
            return response

        responses = [
            provider_response({
                "success": True,
                "data": {"results": [{
                    "station_code": "BHO",
                    "station_name": "Bhopal Junction",
                }]},
            }),
            provider_response({
                "success": True,
                "data": {"results": [{
                    "station_code": "NDLS",
                    "station_name": "New Delhi",
                }]},
            }),
            provider_response({
                "success": True,
                "data": {
                    "matched_by": "city",
                    "trains": [{
                        "train_number": "12345",
                        "train_name": "Example Express",
                        "from_station_code": "BHO",
                        "from_station_name": "Bhopal Junction",
                        "to_station_code": "NDLS",
                        "to_station_name": "New Delhi",
                        "departure_time": "08:00",
                        "arrival_time": "19:00",
                        "duration_minutes": 660,
                        "classes": ["SL", "3A"],
                        "running_days": ["FRI"],
                    }],
                },
            }),
        ]
        with (
            patch("home.Agent.train_agent.RAILCORE_API_KEY", "test-key"),
            patch("home.Agent.train_agent.requests.get", side_effect=responses) as get,
        ):
            result = search_trains("Bhopal", "Delhi", "2099-01-02")

        self.assertEqual(len(result["trains"]), 1)
        self.assertEqual(result["trains"][0]["train_number"], "12345")
        self.assertEqual(get.call_count, 3)
        self.assertEqual(
            get.call_args_list[2].kwargs["params"],
            {
                "from": "BHO",
                "to": "NDLS",
                "date": "2099-01-02",
                "quota": "GN",
                "match": "city",
            },
        )

    def test_train_agent_returns_empty_results_when_railcore_finds_no_route(self):
        def provider_response(payload, status_code):
            response = Mock()
            response.status_code = status_code
            response.json.return_value = payload
            return response

        responses = [
            provider_response({
                "success": True,
                "data": {"results": [{
                    "station_code": "BHO",
                    "station_name": "Bhopal Junction",
                }]},
            }, 200),
            provider_response({
                "success": True,
                "data": {"results": [{
                    "station_code": "NDLS",
                    "station_name": "New Delhi",
                }]},
            }, 200),
            provider_response({
                "success": False,
                "error": {"code": "NO_TRAINS_FOUND"},
            }, 404),
        ]
        with (
            patch("home.Agent.train_agent.RAILCORE_API_KEY", "test-key"),
            patch("home.Agent.train_agent.requests.get", side_effect=responses),
        ):
            result = search_trains("Bhopal", "Delhi", "2099-01-02")

        self.assertEqual(result["trains"], [])

    def test_train_agent_filters_trains_not_running_on_selected_date(self):
        stations = [
            {"code": "BHO", "name": "Bhopal Junction"},
            {"code": "NDLS", "name": "New Delhi"},
        ]
        trains = [
            {"train_number": "12345", "running_days": ["MON"]},
            {"train_number": "67890", "running_days": ["FRI"]},
        ]
        with (
            patch(
                "home.Agent.train_agent._resolve_station",
                side_effect=stations,
            ),
            patch(
                "home.Agent.train_agent._request_data",
                return_value={"trains": trains},
            ),
        ):
            result = search_trains("Bhopal", "Delhi", "2099-01-02")

        self.assertEqual(
            [train["train_number"] for train in result["trains"]],
            ["67890"],
        )

    def test_train_agent_keeps_every_provider_train(self):
        stations = [
            {"code": "BHO", "name": "Bhopal Junction"},
            {"code": "NDLS", "name": "New Delhi"},
        ]
        provider_trains = [
            {"train_number": str(number), "train_name": f"Train {number}"}
            for number in range(35)
        ]
        with (
            patch(
                "home.Agent.train_agent._resolve_station",
                side_effect=stations,
            ),
            patch(
                "home.Agent.train_agent._request_data",
                return_value={"trains": provider_trains},
            ),
        ):
            result = search_trains("Bhopal", "Delhi", "2099-01-02")

        self.assertEqual(len(result["trains"]), 35)


class HotelSearchViewTests(TestCase):
    def create_hotel(self, name, rank, city="Bhopal"):
        return Hotel.objects.create(name=name, city=city, rank=rank)

    def create_offer(self, hotel, suffix, price, **kwargs):
        return HotelOffer.objects.create(
            hotel=hotel,
            provider=kwargs.get("provider", "Example"),
            url=f"https://example.com/{hotel.pk}/{suffix}",
            price_per_night=price,
            check_in=kwargs.get("check_in"),
            check_out=kwargs.get("check_out"),
        )

    def test_search_returns_ranked_top_ten_with_cheapest_three_offers(self):
        for rank in range(1, 13):
            hotel = self.create_hotel(f"Hotel {rank:02d}", rank)
            for suffix, price in (
                ("fourth", 4000),
                ("third", 3000),
                ("first", 1000),
                ("second", 2000),
            ):
                self.create_offer(hotel, suffix, price)
            self.create_hotel(f"Other city hotel {rank:02d}", rank, "Indore")

        response = self.client.get("/api/hotels/", {"city": "bhopal"})

        self.assertEqual(response.status_code, 200)
        hotels = response.json()["hotels"]
        self.assertEqual(len(hotels), 10)
        self.assertEqual([hotel["rank"] for hotel in hotels], list(range(1, 11)))
        self.assertEqual(
            [offer["price_per_night"] for offer in hotels[0]["offers"]],
            ["1000.00", "2000.00", "3000.00"],
        )
        self.assertEqual(
            hotels[0]["offers"][0]["url"],
            f"https://example.com/{Hotel.objects.get(name='Hotel 01').pk}/first",
        )

    def test_search_includes_unpriced_offers_when_fewer_than_three_are_priced(self):
        hotel = self.create_hotel("Mixed Price Hotel", 1)
        self.create_offer(hotel, "priced", 1250)
        self.create_offer(hotel, "no-price-one", None)
        self.create_offer(hotel, "no-price-two", None)
        self.create_offer(hotel, "no-price-three", None)

        response = self.client.get("/api/hotels/", {"city": "Bhopal"})

        self.assertEqual(response.status_code, 200)
        offers = response.json()["hotels"][0]["offers"]
        self.assertEqual(len(offers), 3)
        self.assertEqual(offers[0]["price_per_night"], "1250.00")
        self.assertIsNone(offers[1]["price_per_night"])
        self.assertIsNone(offers[2]["price_per_night"])

    def test_offer_dates_are_returned_for_booking_buttons(self):
        hotel = self.create_hotel("Dated Hotel", 1)
        self.create_offer(
            hotel,
            "stay",
            1200,
            check_in="2026-12-01",
            check_out="2026-12-02",
        )

        response = self.client.get("/api/hotels/", {"city": "Bhopal"})
        offer = response.json()["hotels"][0]["offers"][0]

        self.assertEqual(offer["check_in"], "2026-12-01")
        self.assertEqual(offer["check_out"], "2026-12-02")

    def test_search_reports_empty_destinations_and_rejects_missing_city(self):
        empty_result = self.client.get("/api/hotels/", {"city": "Jaipur"})
        missing_city = self.client.get("/api/hotels/")

        self.assertEqual(empty_result.status_code, 200)
        self.assertEqual(empty_result.json()["hotels"], [])
        self.assertEqual(missing_city.status_code, 400)
