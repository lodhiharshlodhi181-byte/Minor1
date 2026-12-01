from django.db import models


# Create your models here.
class User(models.Model):
    full_name = models.CharField(max_length=100)
    contact_no = models.CharField(max_length=10)
    email = models.EmailField(unique=True)
    username = models.CharField(max_length=50, unique=True)
    password = models.CharField(max_length=100)

    def __str__(self):
        return self.username

from django.db import models

class Place(models.Model):
    place_name = models.CharField(max_length=200)
    city = models.CharField(max_length=100, db_index=True)
    category = models.CharField(max_length=100)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    entry_fee = models.CharField(max_length=50, blank=True)
    opening_time = models.TimeField(null=True, blank=True)
    closing_time = models.TimeField(null=True, blank=True)
    popularity_score = models.IntegerField()

    def __str__(self):
        return self.place_name


class DestinationPlace(models.Model):
    source_row = models.PositiveIntegerField(unique=True)
    destination = models.CharField(max_length=100, db_index=True)
    place_name = models.CharField(max_length=200)
    rating = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
    )
    category = models.CharField(max_length=200, blank=True)
    review_count = models.PositiveIntegerField(null=True, blank=True)
    image_url = models.URLField(max_length=2048, blank=True)

    class Meta:
        ordering = ["destination", "-rating", "-review_count", "place_name"]

    def __str__(self):
        return f"{self.place_name} — {self.destination}"


class SavedItinerary(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="saved_itineraries",
    )
    destination = models.CharField(max_length=120, blank=True)
    plan = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.destination or 'Trip'} — {self.user.username}"


class Hotel(models.Model):
    name = models.CharField(max_length=255)
    city = models.CharField(max_length=120, db_index=True)
    rank = models.PositiveIntegerField()

    class Meta:
        ordering = ["rank", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "city"],
                name="unique_hotel_name_per_city",
            ),
        ]

    def __str__(self):
        return f"{self.name} — {self.city}"


class HotelOffer(models.Model):
    hotel = models.ForeignKey(
        Hotel,
        on_delete=models.CASCADE,
        related_name="offers",
    )
    provider = models.CharField(max_length=120, blank=True)
    url = models.URLField(max_length=2048)
    price_per_night = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    check_in = models.DateField(null=True, blank=True)
    check_out = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["hotel", "url"],
                name="unique_hotel_offer_url",
            ),
        ]

    def __str__(self):
        return f"{self.provider or 'Booking offer'} — {self.hotel.name}"
