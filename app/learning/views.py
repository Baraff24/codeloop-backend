from core.parsers import TutorJSONParser
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response

from .models import Exercise, LearningSession, SessionStatus, StudentProfile
from .serializers import (
    AttemptCreateSerializer,
    AttemptSerializer,
    ClosedSessionSerializer,
    ExerciseFilterSerializer,
    ExerciseSerializer,
    NextExerciseSerializer,
    SessionCreateSerializer,
    SessionSerializer,
)
from .services import get_locked_session, require_active, select_next_exercise, submit_attempt


class ExerciseListAPI(generics.ListAPIView):
    serializer_class = ExerciseSerializer

    @extend_schema(parameters=[ExerciseFilterSerializer])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        filters = ExerciseFilterSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return Exercise.objects.filter(is_active=True, **filters.validated_data)


class ExerciseDetailAPI(generics.RetrieveAPIView):
    serializer_class = ExerciseSerializer
    queryset = Exercise.objects.filter(is_active=True)


class SessionListAPI(generics.ListAPIView):
    parser_classes = [TutorJSONParser]
    serializer_class = SessionSerializer

    def get_queryset(self):
        return LearningSession.objects.filter(user=self.request.user)

    @extend_schema(request=SessionCreateSerializer, responses={201: SessionSerializer})
    @transaction.atomic
    def post(self, request):
        serializer = SessionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile, _ = StudentProfile.objects.get_or_create(user=request.user)
        session = LearningSession.objects.create(
            user=request.user,
            current_difficulty=profile.initial_difficulty,
            **serializer.validated_data,
        )
        return Response(SessionSerializer(session).data, status=status.HTTP_201_CREATED)


class SessionDetailAPI(generics.RetrieveAPIView):
    serializer_class = SessionSerializer

    def get_queryset(self):
        return LearningSession.objects.filter(user=self.request.user)


class SessionCloseAPI(generics.GenericAPIView):
    @extend_schema(request=None, responses={200: ClosedSessionSerializer, 404: None})
    @transaction.atomic
    def post(self, request, pk):
        session = get_locked_session(request.user, pk)
        if session.status == SessionStatus.ACTIVE:
            session.status = SessionStatus.CLOSED
            session.ended_at = timezone.now()
            session.save(update_fields=["status", "ended_at"])
        session.session_xp_earned = session.attempts.aggregate(total=Sum("xp_awarded", default=0))[
            "total"
        ]
        return Response(ClosedSessionSerializer(session).data)


class NextExerciseAPI(generics.GenericAPIView):
    def get_queryset(self):
        return LearningSession.objects.filter(user=self.request.user)

    @extend_schema(responses={200: NextExerciseSerializer, 404: None, 409: None})
    def get(self, request, pk):
        session = self.get_object()
        require_active(session)
        exercise = select_next_exercise(request.user.pk, session.current_difficulty, session.topic)
        result = NextExerciseSerializer(
            {"difficulty": session.current_difficulty, "exercise": exercise}
        )
        return Response(result.data)


class AttemptCreateAPI(generics.GenericAPIView):
    parser_classes = [TutorJSONParser]

    @extend_schema(
        request=AttemptCreateSerializer,
        responses={200: AttemptSerializer, 201: AttemptSerializer, 400: None, 404: None, 409: None},
    )
    def post(self, request):
        serializer = AttemptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        attempt, created = submit_attempt(request.user, **serializer.validated_data)
        return Response(
            AttemptSerializer(attempt).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
