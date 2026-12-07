from django.conf import settings
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone

from .validators import validate_chat_attachment, validate_profile_photo, validate_timezone


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    profile_photo = models.ImageField(
        upload_to="profile_photos/",
        blank=True,
        validators=[
            validate_profile_photo,
            FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png", "webp"]),
        ],
    )
    bio = models.TextField(blank=True)
    location = models.CharField(max_length=100, blank=True)
    availability = models.CharField(max_length=200, blank=True, help_text="For example: Weekdays after 5pm")
    timezone = models.CharField(
        max_length=64,
        default=settings.TIME_ZONE,
        validators=[validate_timezone],
    )

    def __str__(self):
        return f"{self.user.username}'s profile"


class WeeklyAvailability(models.Model):
    WEEKDAY_CHOICES = [
        (0, "Monday"),
        (1, "Tuesday"),
        (2, "Wednesday"),
        (3, "Thursday"),
        (4, "Friday"),
        (5, "Saturday"),
        (6, "Sunday"),
    ]

    profile = models.ForeignKey(
        Profile,
        on_delete=models.CASCADE,
        related_name="weekly_availability",
    )
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        ordering = ["weekday", "start_time"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "weekday", "start_time", "end_time"],
                name="unique_weekly_availability_window",
            ),
            models.CheckConstraint(
                condition=models.Q(start_time__lt=models.F("end_time")),
                name="weekly_availability_end_after_start",
            ),
        ]

    def __str__(self):
        return f"{self.profile.user.username}: {self.get_weekday_display()} {self.start_time}-{self.end_time}"


class Skill(models.Model):
    name = models.CharField(max_length=80, unique=True)
    category = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class SkillOffering(models.Model):
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    LEVEL_CHOICES = [
        (BEGINNER, "Beginner"),
        (INTERMEDIATE, "Intermediate"),
        (ADVANCED, "Advanced"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="skill_offerings")
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name="offerings")
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, default=INTERMEDIATE)
    years_experience = models.PositiveSmallIntegerField(default=1)

    class Meta:
        unique_together = [("user", "skill")]
        ordering = ["skill__name"]

    def __str__(self):
        return f"{self.user.username} teaches {self.skill.name}"


class LearningGoal(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="learning_goals")
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name="learning_goals")
    target_date = models.DateField(null=True, blank=True)
    progress = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["target_date", "-created_at"]

    def __str__(self):
        return f"{self.user.username}'s goal: {self.skill.name}"


class LearningMilestone(models.Model):
    goal = models.ForeignKey(
        LearningGoal,
        on_delete=models.CASCADE,
        related_name="milestones",
    )
    title = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    position = models.PositiveSmallIntegerField()
    is_complete = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["goal", "position"],
                name="unique_learning_milestone_position_per_goal",
            ),
        ]

    def __str__(self):
        return f"{self.goal.skill.name}: {self.title}"


class LearningResource(models.Model):
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name="learning_resources",
    )
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    url = models.URLField(max_length=2048)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(
                fields=["skill", "title"],
                name="unique_learning_resource_title_per_skill",
            ),
        ]

    def __str__(self):
        return f"{self.title} ({self.skill.name})"


class SessionBooking(models.Model):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (ACCEPTED, "Accepted"),
        (DECLINED, "Declined"),
        (COMPLETED, "Completed"),
        (CANCELLED, "Cancelled"),
    ]

    learner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="learning_sessions")
    mentor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="mentoring_sessions")
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name="sessions")
    scheduled_for = models.DateTimeField()
    duration_minutes = models.PositiveSmallIntegerField(default=60)
    agenda = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    learner_reminder_sent_at = models.DateTimeField(null=True, blank=True)
    mentor_reminder_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["scheduled_for"]

    def __str__(self):
        return f"{self.skill} session: {self.learner} with {self.mentor}"

    @property
    def is_upcoming(self):
        return self.scheduled_for >= timezone.now()


class SkillCreditTransaction(models.Model):
    EARNED = "earned"
    SPENT = "spent"
    REFUNDED = "refunded"
    WELCOME = "welcome"
    TRANSACTION_TYPES = [
        (EARNED, "Earned"),
        (SPENT, "Spent"),
        (REFUNDED, "Refunded"),
        (WELCOME, "Welcome credit"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="skill_credit_transactions",
    )
    booking = models.ForeignKey(
        SessionBooking,
        on_delete=models.CASCADE,
        related_name="credit_transactions",
        null=True,
        blank=True,
    )
    transaction_type = models.CharField(max_length=10, choices=TRANSACTION_TYPES)
    amount = models.SmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["booking", "transaction_type"],
                condition=models.Q(booking__isnull=False),
                name="unique_skill_credit_transaction_per_booking_type",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(transaction_type="welcome"),
                name="unique_skill_credit_welcome_per_user",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(transaction_type="spent", amount=-1)
                    | models.Q(
                        transaction_type__in=["earned", "refunded", "welcome"],
                        amount=1,
                    )
                ),
                name="skill_credit_amount_matches_type",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(transaction_type="welcome", booking__isnull=True)
                    | models.Q(
                        transaction_type__in=["earned", "spent", "refunded"],
                        booking__isnull=False,
                    )
                ),
                name="skill_credit_booking_matches_type",
            ),
        ]

    @classmethod
    def balance_for(cls, user):
        return cls.objects.filter(user=user).aggregate(balance=Sum("amount"))["balance"] or 0

    def __str__(self):
        return f"{self.get_transaction_type_display()} {self.amount} credit for {self.user}"


class StudyGroup(models.Model):
    SCHEDULED = "scheduled"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (SCHEDULED, "Scheduled"),
        (CANCELLED, "Cancelled"),
    ]
    MAX_PARTICIPANTS = 8

    topic = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="hosted_study_groups",
    )
    scheduled_for = models.DateTimeField()
    duration_minutes = models.PositiveSmallIntegerField(default=60)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=SCHEDULED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["scheduled_for", "-created_at"]

    def __str__(self):
        return f"{self.topic} study group"


class StudyGroupInvitation(models.Model):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (ACCEPTED, "Accepted"),
        (DECLINED, "Declined"),
    ]

    group = models.ForeignKey(
        StudyGroup,
        on_delete=models.CASCADE,
        related_name="invitations",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="study_group_invitations",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["group", "user"],
                name="unique_study_group_invitation_per_user",
            ),
        ]

    def __str__(self):
        return f"{self.user} invited to {self.group}"


class SessionReview(models.Model):
    booking = models.OneToOneField(SessionBooking, on_delete=models.CASCADE, related_name="review")
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.rating}/5 for {self.booking}"


class EmailOTP(models.Model):
    SIGNUP = "signup"
    PASSWORD_RESET = "password_reset"
    PURPOSE_CHOICES = [
        (SIGNUP, "Account signup"),
        (PASSWORD_RESET, "Password reset"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="email_otps",
    )
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "purpose"], name="unique_email_otp_per_purpose"),
        ]


class ChatConversation(models.Model):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (ACCEPTED, "Accepted"),
        (DECLINED, "Declined"),
    ]

    participant_one = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_conversations_as_one",
    )
    participant_two = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_conversations_as_two",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_requests_sent",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["participant_one", "participant_two"],
                name="unique_chat_participant_pair",
            ),
            models.CheckConstraint(
                condition=models.Q(participant_one__lt=models.F("participant_two")),
                name="chat_participants_in_order",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(requested_by=models.F("participant_one"))
                    | models.Q(requested_by=models.F("participant_two"))
                ),
                name="chat_requester_is_participant",
            ),
        ]

    def __str__(self):
        return f"Chat between {self.participant_one} and {self.participant_two}"

    def other_participant(self, user):
        if user.pk == self.participant_one_id:
            return self.participant_two
        if user.pk == self.participant_two_id:
            return self.participant_one
        raise ValueError("User is not a participant in this conversation.")


class ChatMessage(models.Model):
    conversation = models.ForeignKey(
        ChatConversation,
        on_delete=models.CASCADE,
        related_name="chat_messages",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_chat_messages",
    )
    text = models.TextField(blank=True, max_length=5000)
    attachment = models.FileField(
        upload_to="chat_attachments/%Y/%m/%d/",
        blank=True,
        validators=[validate_chat_attachment],
    )
    attachment_name = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["conversation", "created_at"])]

    def __str__(self):
        return f"Message from {self.sender} in chat {self.conversation_id}"
