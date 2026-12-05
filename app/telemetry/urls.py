from django.urls import path
from django.views.decorators.cache import never_cache

from .views import EventDetailAPI, EventListAPI

app_name = "telemetry"
urlpatterns = [
    path("events/", never_cache(EventListAPI.as_view()), name="event-list"),
    path("events/<uuid:pk>/", never_cache(EventDetailAPI.as_view()), name="event-detail"),
]
