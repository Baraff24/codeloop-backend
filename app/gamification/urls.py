from django.urls import path
from django.views.decorators.cache import never_cache

from .views import ProgressAPI

app_name = "gamification"
urlpatterns = [path("me/progress/", never_cache(ProgressAPI.as_view()), name="my-progress")]
