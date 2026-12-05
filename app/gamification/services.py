from .models import ExerciseProgress


class RewardService:
    @staticmethod
    def award_first_completion(user, exercise):
        # The database uniqueness constraint also covers races across different sessions.
        return ExerciseProgress.objects.get_or_create(
            user=user, exercise=exercise, defaults={"xp_awarded": exercise.base_xp}
        )
