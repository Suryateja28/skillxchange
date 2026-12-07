from django import forms
from django.conf import settings
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from zoneinfo import available_timezones

from django.utils.text import get_valid_filename
from django.utils import timezone

from .models import (
    ChatConversation,
    ChatMessage,
    LearningGoal,
    LearningMilestone,
    Profile,
    SessionBooking,
    SessionReview,
    Skill,
    StudyGroup,
    WeeklyAvailability,
)
from .validators import validate_chat_attachment


class SignUpForm(UserCreationForm):
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=150, required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "email")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class PasswordResetRequestForm(forms.Form):
    email = forms.EmailField(label="Email")

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class EmailOTPForm(forms.Form):
    code = forms.RegexField(
        regex=r"^\d{6}$",
        label="6-digit code",
        error_messages={"invalid": "Enter the 6-digit code from your email."},
        widget=forms.TextInput(
            attrs={
                "autocomplete": "one-time-code",
                "inputmode": "numeric",
                "maxlength": "6",
                "placeholder": "000000",
            }
        ),
    )


class ProfileForm(forms.ModelForm):
    timezone = forms.ChoiceField(
        choices=[(name, name) for name in sorted(available_timezones())],
        required=False,
        label="Timezone",
        help_text="Times you enter and see are displayed in this timezone.",
    )
    clear_profile_photo = forms.BooleanField(required=False, label="Remove current photo")
    teaching_skills = forms.ModelMultipleChoiceField(
        queryset=Skill.objects.all(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Select the skills you can teach.",
    )

    class Meta:
        model = Profile
        fields = (
            "profile_photo",
            "clear_profile_photo",
            "bio",
            "location",
            "availability",
            "timezone",
        )
        widgets = {
            "profile_photo": forms.FileInput(
                attrs={"accept": ".jpg,.jpeg,.png,.webp"}
            ),
            "bio": forms.Textarea(attrs={"rows": 4}),
            "availability": forms.TextInput(attrs={"placeholder": "Weekdays after 5pm"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["profile_photo"].help_text = (
            "Choose a JPG, PNG, or WebP image up to 5 MB. Only signed-in members can view it."
        )
        self.fields["availability"].label = "Additional availability notes"
        if self.instance.pk:
            self.fields["teaching_skills"].initial = self.instance.user.skill_offerings.values_list(
                "skill_id", flat=True
            )

    def clean_timezone(self):
        return self.cleaned_data.get("timezone") or self.instance.timezone or settings.TIME_ZONE

    def clean(self):
        cleaned_data = super().clean()
        photo_upload_key = self.add_prefix("profile_photo")
        if cleaned_data.get("clear_profile_photo") and self.files.get(photo_upload_key):
            raise forms.ValidationError("Choose a new photo or remove the current one, not both.")
        return cleaned_data


class LearningGoalForm(forms.ModelForm):
    class Meta:
        model = LearningGoal
        fields = ("skill", "target_date", "progress", "notes")
        widgets = {
            "target_date": forms.DateInput(attrs={"type": "date"}),
            "progress": forms.NumberInput(attrs={"min": 0, "max": 100}),
            "notes": forms.Textarea(attrs={"rows": 3, "placeholder": "What would you like to achieve?"}),
        }


class LearningMilestoneForm(forms.ModelForm):
    class Meta:
        model = LearningMilestone
        fields = ("title", "description")
        widgets = {
            "description": forms.Textarea(
                attrs={"rows": 3, "placeholder": "What will you learn or practice?"}
            ),
        }


class BookingForm(forms.ModelForm):
    class Meta:
        model = SessionBooking
        fields = ("scheduled_for", "duration_minutes", "agenda")
        widgets = {
            "scheduled_for": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "duration_minutes": forms.Select(choices=[(30, "30 minutes"), (60, "1 hour"), (90, "90 minutes")]),
            "agenda": forms.Textarea(attrs={"rows": 4, "placeholder": "What would you like to work on together?"}),
        }

    def clean_scheduled_for(self):
        scheduled_for = self.cleaned_data["scheduled_for"]
        from django.utils import timezone

        if scheduled_for <= timezone.now():
            raise forms.ValidationError("Choose a time in the future.")
        return scheduled_for


class WeeklyAvailabilityForm(forms.ModelForm):
    class Meta:
        model = WeeklyAvailability
        fields = ("weekday", "start_time", "end_time")
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        self.profile = kwargs.pop("profile", None)
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        weekday = cleaned_data.get("weekday")
        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")
        if start_time and end_time:
            if start_time >= end_time:
                self.add_error("end_time", "End time must be later than start time.")
            elif self.profile and weekday is not None:
                overlaps = WeeklyAvailability.objects.filter(
                    profile=self.profile,
                    weekday=weekday,
                    start_time__lt=end_time,
                    end_time__gt=start_time,
                )
                if self.instance.pk:
                    overlaps = overlaps.exclude(pk=self.instance.pk)
                if overlaps.exists():
                    raise forms.ValidationError(
                        "This time overlaps another availability slot for that day."
                    )
        return cleaned_data


class StudyGroupForm(forms.ModelForm):
    invitees = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        required=True,
        widget=forms.CheckboxSelectMultiple,
        help_text="Invite up to 7 connected peers. The host counts toward the 8-person limit.",
    )

    class Meta:
        model = StudyGroup
        fields = ("topic", "description", "scheduled_for", "duration_minutes")
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "scheduled_for": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "duration_minutes": forms.Select(
                choices=[(30, "30 minutes"), (60, "1 hour"), (90, "90 minutes")]
            ),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        scheduled_for_field = self.fields["scheduled_for"]
        scheduled_for_field.help_text = (
            "Choose any future date and time. Use the month selector or arrows "
            "in the calendar to move to later dates."
        )
        scheduled_for_field.widget.attrs["min"] = timezone.localtime().strftime(
            "%Y-%m-%dT%H:%M"
        )
        if user is not None:
            connections = ChatConversation.objects.filter(
                Q(participant_one=user) | Q(participant_two=user),
                status=ChatConversation.ACCEPTED,
            ).values_list("participant_one_id", "participant_two_id")
            connected_user_ids = {
                user_id
                for participant_one_id, participant_two_id in connections
                for user_id in (participant_one_id, participant_two_id)
                if user_id != user.pk
            }
            self.fields["invitees"].queryset = User.objects.filter(
                pk__in=connected_user_ids,
                is_active=True,
            ).order_by("first_name", "username")

    def clean_invitees(self):
        invitees = self.cleaned_data["invitees"]
        if len(invitees) > StudyGroup.MAX_PARTICIPANTS - 1:
            raise forms.ValidationError(
                f"Invite no more than {StudyGroup.MAX_PARTICIPANTS - 1} peers."
            )
        return invitees

    def clean_scheduled_for(self):
        scheduled_for = self.cleaned_data["scheduled_for"]
        if scheduled_for <= timezone.now():
            raise forms.ValidationError("Choose a study time in the future.")
        return scheduled_for


class SessionReviewForm(forms.ModelForm):
    class Meta:
        model = SessionReview
        fields = ("rating", "comment")
        widgets = {
            "rating": forms.Select(choices=[(i, f"{i} / 5") for i in range(1, 6)]),
            "comment": forms.Textarea(attrs={"rows": 3, "placeholder": "Share a helpful note about your session"}),
        }


class ChatMessageForm(forms.ModelForm):
    class Meta:
        model = ChatMessage
        fields = ("text", "attachment")
        widgets = {
            "text": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "Write a message...",
                    "maxlength": 5000,
                }
            ),
            "attachment": forms.ClearableFileInput(),
        }

    def clean_text(self):
        return self.cleaned_data["text"].strip()

    def clean_attachment(self):
        attachment = self.cleaned_data.get("attachment")
        if attachment:
            original_name = attachment.name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
            attachment.name = get_valid_filename(original_name)[:255] or "attachment"
            try:
                validate_chat_attachment(attachment)
            except DjangoValidationError as error:
                raise forms.ValidationError(error.messages) from error
        return attachment

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get("text") and not cleaned_data.get("attachment"):
            raise forms.ValidationError("Write a message or attach a file before sending.")
        return cleaned_data
