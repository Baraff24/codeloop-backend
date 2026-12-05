from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response

from .api import TutorAccess, TutorView
from .models import Exercise, LearningSession
from .serializers import (
    AttemptCreateSerializer,
    AttemptSerializer,
    ExerciseFilterSerializer,
    ExerciseSerializer,
    NextExerciseSerializer,
    SessionCreateSerializer,
    SessionSerializer,
)
from .services import AttemptService, ExerciseSelector
from .sessions import close_session, open_session, require_active


class ExerciseListAPI(TutorAccess, generics.ListAPIView):
    serializer_class = ExerciseSerializer

    @extend_schema(parameters=[ExerciseFilterSerializer])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        filters = ExerciseFilterSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return Exercise.objects.filter(is_active=True, **filters.validated_data)


class ExerciseDetailAPI(TutorAccess, generics.RetrieveAPIView):
    serializer_class = ExerciseSerializer
    queryset = Exercise.objects.filter(is_active=True)


class SessionListAPI(TutorAccess, generics.ListAPIView):
    serializer_class = SessionSerializer

    def get_queryset(self):
        return LearningSession.objects.filter(user=self.request.user)

    @extend_schema(request=SessionCreateSerializer, responses={201: SessionSerializer})
    def post(self, request):
        serializer = SessionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = open_session(request.user, **serializer.validated_data)
        return Response(SessionSerializer(session).data, status=status.HTTP_201_CREATED)


class SessionDetailAPI(TutorAccess, generics.RetrieveAPIView):
    serializer_class = SessionSerializer

    def get_queryset(self):
        return LearningSession.objects.filter(user=self.request.user)


class SessionCloseAPI(TutorView):
    @extend_schema(request=None, responses={200: SessionSerializer, 404: None})
    def post(self, request, pk):
        return Response(SessionSerializer(close_session(request.user, pk)).data)


class NextExerciseAPI(TutorView):
    def get_queryset(self):
        return LearningSession.objects.filter(user=self.request.user)

    @extend_schema(responses={200: NextExerciseSerializer, 404: None, 409: None})
    def get(self, request, pk):
        session = self.get_object()
        require_active(session)
        exercise = ExerciseSelector.select_next(
            request.user.pk, session.current_difficulty, session.topic
        )
        result = NextExerciseSerializer(
            {"difficulty": session.current_difficulty, "exercise": exercise}
        )
        return Response(result.data)


class AttemptCreateAPI(TutorView):
    @extend_schema(
        request=AttemptCreateSerializer,
        responses={200: AttemptSerializer, 201: AttemptSerializer, 400: None, 404: None, 409: None},
    )
    def post(self, request):
        serializer = AttemptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        attempt, created = AttemptService.submit(request.user, **serializer.validated_data)
        return Response(
            AttemptSerializer(attempt).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
