from django.urls import path
from . import views

urlpatterns = [
    path('', views.landing, name='landing'),
    path('explore/', views.explore, name='explore'),
    path('signup/', views.signup, name='signup'),
    path('login/', views.login, name='login'),
    path('profile/', views.profile, name='profile'),
    path('logout/', views.logout, name='logout'),
    path('itinerary/save/', views.save_itinerary, name='save_itinerary'),
    path("api/places/", views.search_places, name="search_places"),
    path("api/hotels/", views.search_hotels, name="search_hotels"),
    path("api/route-distance/", views.route_distance, name="route_distance"),
    path("api/flights/", views.search_flight_options, name="search_flight_options"),
    path("api/trains/", views.search_train_options, name="search_train_options"),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('what-if/', views.what_if, name='what_if'),
    path('plantrip/', views.plantrip, name='plantrip'),
    path('itinerary/', views.itinerary, name='itinerary'),
    path(
        'generate-ai-trips/',
        views.generate_ai_trips,
        name='generate_ai_trips',
    ),
    path('ai-chat/', views.ai_travel_chat, name='ai_travel_chat'),
    path("plantrip/", views.plantrip, name="plantrip"),
    path("api/generate-trip/", views.generate_ai_trip, name="generate_ai_trip"),
]
