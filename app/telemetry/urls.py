from django.urls import path

from .views import EventDetailAPI, EventListAPI

app_name = "telemetry"
urlpatterns = [
    path("events/", EventListAPI.as_view(), name="event-list"),
    path("events/<uuid:pk>/", EventDetailAPI.as_view(), name="event-detail"),
]
