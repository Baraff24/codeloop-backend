from django.urls import path

from .views import (
    AttemptCreateAPI,
    ExerciseDetailAPI,
    ExerciseListAPI,
    NextExerciseAPI,
    SessionCloseAPI,
    SessionDetailAPI,
    SessionListAPI,
)

app_name = "learning"
urlpatterns = [
    path("exercises/", ExerciseListAPI.as_view(), name="exercise-list"),
    path("exercises/<uuid:pk>/", ExerciseDetailAPI.as_view(), name="exercise-detail"),
    path("sessions/", SessionListAPI.as_view(), name="session-list"),
    path("sessions/<uuid:pk>/", SessionDetailAPI.as_view(), name="session-detail"),
    path("sessions/<uuid:pk>/close/", SessionCloseAPI.as_view(), name="session-close"),
    path("sessions/<uuid:pk>/next-exercise/", NextExerciseAPI.as_view(), name="next-exercise"),
    path("attempts/", AttemptCreateAPI.as_view(), name="attempt-create"),
]
