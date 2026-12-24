from adaptation.models import ResponseStatus
from adaptation.services import choose_available_level, pending_choices, respond_to_decision
from core.parsers import TutorJSONParser
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response

from .models import Exercise, LearningSession, SessionStatus, StudentProfile
from .serializers import (
    AttemptCreateSerializer,
    AttemptSerializer,
    ClosedSessionSerializer,
    DecisionResponseSerializer,
    ExerciseFilterSerializer,
    ExerciseSerializer,
    LevelChoiceSerializer,
    NextExerciseQuerySerializer,
    NextExerciseSerializer,
    SessionCreateSerializer,
    SessionDetailSerializer,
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
        topic = serializer.validated_data["topic"]
        level = profile.initial_difficulty
        if start := serializer.validated_data.get("starting_exercise_id"):
            available = Exercise.objects.filter(is_active=True)
            if topic:
                available = available.filter(topic=topic)
            exercise = get_object_or_404(available, pk=start)
            topic, level = exercise.topic, exercise.difficulty
        session = LearningSession.objects.create(
            user=request.user,
            current_difficulty=level,
            topic=topic,
        )
        return Response(SessionSerializer(session).data, status=status.HTTP_201_CREATED)


class SessionDetailAPI(generics.RetrieveAPIView):
    serializer_class = SessionDetailSerializer

    def get_queryset(self):
        return LearningSession.objects.filter(user=self.request.user)


class SessionCloseAPI(generics.GenericAPIView):
    @extend_schema(request=None, responses={200: ClosedSessionSerializer, 404: None})
    @transaction.atomic
    def post(self, request, pk):
        session = get_locked_session(request.user, pk)
        if session.status == SessionStatus.ACTIVE:
            pending_choices(session).update(response_status=ResponseStatus.EXPIRED)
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

    @extend_schema(
        parameters=[NextExerciseQuerySerializer],
        responses={200: NextExerciseSerializer, 404: None, 409: None},
    )
    def get(self, request, pk):
        session = self.get_object()
        require_active(session)
        query = NextExerciseQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        current_id = query.validated_data.get("current_exercise_id")
        skill = None
        if current_id:
            skill = (
                Exercise.objects.filter(pk=current_id, is_active=True)
                .values_list("skill", flat=True)
                .first()
            )
        level = session.current_difficulty

        def select(target):
            return select_next_exercise(
                request.user.pk, target, session.topic, exclude_id=current_id, skill=skill
            )

        exercise = select(level)
        alternatives = []
        reason = "NEXT_AVAILABLE"
        if not exercise:
            if current_id and select_next_exercise(request.user.pk, level, session.topic):
                reason = "CURRENT_ONLY"
            else:
                levels = sorted({1, 2, 3} - {level}, key=lambda n: (abs(n - level), -n))
                alternatives = [candidate for n in levels if (candidate := select(n))]
                reason = "LEVEL_COMPLETE" if alternatives else "CATALOGUE_COMPLETE"
        result = NextExerciseSerializer(
            {
                "difficulty": level,
                "exercise": exercise,
                "alternatives": alternatives,
                "reason_code": reason,
            }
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


class RespondAPI(generics.GenericAPIView):
    parser_classes = [TutorJSONParser]
    serializer_class = DecisionResponseSerializer

    @extend_schema(responses={200: SessionDetailSerializer, 404: None, 409: None})
    def post(self, request, pk):
        payload = self.get_serializer(data=request.data)
        payload.is_valid(raise_exception=True)
        session = respond_to_decision(request.user, pk, payload.validated_data["choice"])
        return Response(SessionDetailSerializer(session).data)


class ChooseLevelAPI(generics.GenericAPIView):
    parser_classes = [TutorJSONParser]
    serializer_class = LevelChoiceSerializer

    @extend_schema(responses={200: SessionDetailSerializer, 404: None, 409: None})
    def post(self, request, pk):
        payload = self.get_serializer(data=request.data)
        payload.is_valid(raise_exception=True)
        session = choose_available_level(request.user, pk, payload.validated_data["difficulty"])
        return Response(SessionDetailSerializer(session).data)
