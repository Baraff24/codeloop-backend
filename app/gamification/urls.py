from django.urls import path

from .views import ProgressAPI

app_name = "gamification"
urlpatterns = [path("me/progress/", ProgressAPI.as_view(), name="my-progress")]
