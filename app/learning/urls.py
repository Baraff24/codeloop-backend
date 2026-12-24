from django.urls import path
from django.views.decorators.cache import never_cache

from .views import (
    AttemptCreateAPI,
    ChooseLevelAPI,
    ExerciseDetailAPI,
    ExerciseListAPI,
    NextExerciseAPI,
    SessionCloseAPI,
    SessionDetailAPI,
    SessionListAPI,
)

app_name = "learning"
urlpatterns = [
    path("sessions/<uuid:pk>/level/", never_cache(ChooseLevelAPI.as_view()), name="choose-level"),
    path("exercises/", never_cache(ExerciseListAPI.as_view()), name="exercise-list"),
    path("exercises/<uuid:pk>/", never_cache(ExerciseDetailAPI.as_view()), name="exercise-detail"),
    path("sessions/", never_cache(SessionListAPI.as_view()), name="session-list"),
    path("sessions/<uuid:pk>/", never_cache(SessionDetailAPI.as_view()), name="session-detail"),
    path("sessions/<uuid:pk>/close/", never_cache(SessionCloseAPI.as_view()), name="session-close"),
    path(
        "sessions/<uuid:pk>/next-exercise/",
        never_cache(NextExerciseAPI.as_view()),
        name="next-exercise",
    ),
    path("attempts/", never_cache(AttemptCreateAPI.as_view()), name="attempt-create"),
]
