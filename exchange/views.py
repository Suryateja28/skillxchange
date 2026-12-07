import calendar as calendar_module
import logging
import mimetypes
from datetime import date, datetime, time, timedelta, timezone as datetime_timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Avg, Count, Max, Q
from django.http import FileResponse, Http404, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as date_format
from django.utils.text import get_valid_filename
from django.views.decorators.http import require_GET, require_POST

from .forms import (
    BookingForm,
    ChatMessageForm,
    EmailOTPForm,
    LearningGoalForm,
    LearningMilestoneForm,
    PasswordResetRequestForm,
    ProfileForm,
    SessionReviewForm,
    SignUpForm,
    StudyGroupForm,
    WeeklyAvailabilityForm,
)
from .models import (
    ChatConversation,
    ChatMessage,
    EmailOTP,
    LearningGoal,
    LearningMilestone,
    LearningResource,
    Profile,
    SessionBooking,
    SessionReview,
    SkillCreditTransaction,
    SkillOffering,
    StudyGroup,
    StudyGroupInvitation,
    WeeklyAvailability,
)
from .otp import OTPEmailError, issue_email_otp, verify_email_otp


logger = logging.getLogger(__name__)


def home(request):
    featured_mentors = (
        SkillOffering.objects.select_related("user", "skill")
        .filter(user__is_active=True)
        .values(
            "user_id",
            "user__username",
            "user__first_name",
            "user__profile__profile_photo",
        )
        .annotate(skill_count=Count("skill", distinct=True))
        .order_by("-skill_count")[:4]
    )
    return render(request, "exchange/home.html", {"featured_mentors": featured_mentors})


def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.is_active = False
        user.save()
        Profile.objects.create(user=user)
        request.session["signup_verification_user_id"] = user.pk
        try:
            issue_email_otp(user, EmailOTP.SIGNUP)
        except OTPEmailError:
            logger.exception("Could not send signup verification email.")
            messages.error(request, "Your account was created, but the verification email could not be sent. Please try resending the code.")
        else:
            messages.success(request, "We sent a verification code to your email.")
        return redirect("verify-email")
    return render(request, "registration/signup.html", {"form": form})


def verify_email(request):
    user_id = request.session.get("signup_verification_user_id")
    user = User.objects.filter(pk=user_id, is_active=False).first()
    if user is None:
        request.session.pop("signup_verification_user_id", None)
        return redirect("signup")

    form = EmailOTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            result = verify_email_otp(user, EmailOTP.SIGNUP, form.cleaned_data["code"])
            if result == "valid":
                user = User.objects.select_for_update().get(pk=user.pk)
                user.is_active = True
                user.save(update_fields=["is_active"])
                SkillCreditTransaction.objects.get_or_create(
                    user=user,
                    transaction_type=SkillCreditTransaction.WELCOME,
                    booking=None,
                    defaults={"amount": 1},
                )
        if result == "valid":
            request.session.pop("signup_verification_user_id", None)
            login(request, user)
            messages.success(
                request,
                "Your email is verified. We added 1 starter skill-swap credit to your account.",
            )
            return redirect("profile")
        if result == "expired":
            messages.error(request, "That code has expired. Request a new one.")
        elif result == "locked":
            messages.error(request, "Too many incorrect attempts. Request a new code.")
        else:
            messages.error(request, "That code is incorrect or has already been used.")

    return render(request, "registration/verify_email.html", {"form": form, "email": user.email})


@require_POST
def resend_signup_otp(request):
    user_id = request.session.get("signup_verification_user_id")
    user = User.objects.filter(pk=user_id, is_active=False).first()
    if user is None:
        request.session.pop("signup_verification_user_id", None)
        return redirect("signup")
    try:
        retry_after = issue_email_otp(user, EmailOTP.SIGNUP)
    except OTPEmailError:
        logger.exception("Could not resend signup verification email.")
        messages.error(request, "The verification email could not be sent. Please try again later.")
    else:
        if retry_after:
            messages.info(request, f"Please wait {retry_after} seconds before requesting another code.")
        else:
            messages.success(request, "A new verification code was sent.")
    return redirect("verify-email")


def password_reset_request(request):
    form = PasswordResetRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        request.session["password_reset_email"] = email
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            try:
                issue_email_otp(user, EmailOTP.PASSWORD_RESET)
            except OTPEmailError:
                logger.exception("Could not send password reset verification email.")
        messages.info(request, "If an account exists for that email, a verification code has been sent.")
        return redirect("password-reset-verify")
    return render(request, "registration/password_reset_form.html", {"form": form})


def password_reset_verify(request):
    email = request.session.get("password_reset_email")
    if not email:
        return redirect("password_reset")
    user = User.objects.filter(email__iexact=email, is_active=True).first()
    form = EmailOTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        result = (
            verify_email_otp(user, EmailOTP.PASSWORD_RESET, form.cleaned_data["code"])
            if user
            else "invalid"
        )
        if result == "valid":
            request.session.pop("password_reset_email", None)
            request.session["password_reset_user_id"] = user.pk
            request.session["password_reset_verified_at"] = int(timezone.now().timestamp())
            request.session.set_expiry(600)
            return redirect("password-reset-change")
        if result == "expired":
            messages.error(request, "That code has expired. Request a new one.")
        elif result == "locked":
            messages.error(request, "Too many incorrect attempts. Request a new code.")
        else:
            messages.error(request, "That code is incorrect or has already been used.")
    return render(request, "registration/password_reset_verify.html", {"form": form, "email": email})


@require_POST
def resend_password_reset_otp(request):
    email = request.session.get("password_reset_email")
    if not email:
        return redirect("password_reset")
    user = User.objects.filter(email__iexact=email, is_active=True).first()
    if user:
        try:
            retry_after = issue_email_otp(user, EmailOTP.PASSWORD_RESET)
        except OTPEmailError:
            logger.exception("Could not resend password reset verification email.")
        else:
            if retry_after:
                messages.info(request, f"Please wait {retry_after} seconds before requesting another code.")
            else:
                messages.success(request, "A new code was sent if an account exists for that email.")
    else:
        messages.success(request, "A new code was sent if an account exists for that email.")
    return redirect("password-reset-verify")


def password_reset_change(request):
    user_id = request.session.get("password_reset_user_id")
    verified_at = request.session.get("password_reset_verified_at")
    if (
        not user_id
        or not verified_at
        or timezone.now().timestamp() - verified_at > 600
    ):
        request.session.pop("password_reset_user_id", None)
        request.session.pop("password_reset_verified_at", None)
        return redirect("password_reset")

    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        request.session.pop("password_reset_user_id", None)
        request.session.pop("password_reset_verified_at", None)
        return redirect("password_reset")

    form = SetPasswordForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        request.session.pop("password_reset_user_id", None)
        request.session.pop("password_reset_verified_at", None)
        messages.success(request, "Your password has been updated. You can now log in.")
        return redirect("password_reset_complete")
    return render(request, "registration/password_reset_change.html", {"form": form})


@login_required
def dashboard(request):
    goals = LearningGoal.objects.filter(user=request.user).select_related("skill")
    goal_skill_ids = goals.values_list("skill_id", flat=True)
    recommendations = (
        SkillOffering.objects.filter(skill_id__in=goal_skill_ids)
        .filter(user__is_active=True)
        .exclude(user=request.user)
        .select_related("user", "skill")
        .annotate(rating=Avg("user__mentoring_sessions__review__rating"))
        .order_by("-rating", "user__username")
        .distinct()[:4]
    )
    upcoming = (
        SessionBooking.objects.filter(
            Q(learner=request.user) | Q(mentor=request.user),
            scheduled_for__gte=timezone.now(),
        )
        .exclude(status__in=[SessionBooking.CANCELLED, SessionBooking.DECLINED])
        .select_related("learner", "mentor", "skill")
        .order_by("scheduled_for")[:3]
    )
    return render(
        request,
        "exchange/dashboard.html",
        {
            "goals": goals[:3],
            "recommendations": recommendations,
            "upcoming": upcoming,
            "goal_count": goals.count(),
            "session_count": SessionBooking.objects.filter(
                Q(learner=request.user) | Q(mentor=request.user)
            ).count(),
        },
    )


def mentor_list(request):
    search = request.GET.get("q", "").strip()
    offerings = (
        SkillOffering.objects.select_related("user", "skill")
        .filter(user__is_active=True)
        .annotate(rating=Avg("user__mentoring_sessions__review__rating"))
        .order_by("-rating", "skill__name", "user__username")
    )
    if search:
        offerings = offerings.filter(
            Q(skill__name__icontains=search)
            | Q(skill__category__icontains=search)
            | Q(user__username__icontains=search)
            | Q(user__first_name__icontains=search)
        )
    return render(request, "exchange/mentor_list.html", {"offerings": offerings, "search": search})


def mentor_detail(request, user_id):
    offerings = SkillOffering.objects.filter(user_id=user_id).select_related("user", "skill")
    mentor = get_object_or_404(
        User.objects.select_related("profile").distinct(),
        pk=user_id,
        is_active=True,
        skill_offerings__isnull=False,
    )
    reviews = (
        SessionReview.objects.filter(booking__mentor=mentor)
        .select_related("booking__learner", "booking__skill")
        .order_by("-created_at")[:5]
    )
    rating = SessionReview.objects.filter(booking__mentor=mentor).aggregate(value=Avg("rating"))["value"]
    mentor_profile, _ = Profile.objects.get_or_create(user=mentor)
    weekly_availability = mentor_profile.weekly_availability.all()
    return render(
        request,
        "exchange/mentor_detail.html",
        {
            "mentor": mentor,
            "offerings": offerings,
            "reviews": reviews,
            "rating": rating,
            "weekly_availability": weekly_availability,
            "mentor_timezone": mentor_profile.timezone,
        },
    )


def _fits_weekly_availability(start, duration_minutes, profile):
    start_utc = start.astimezone(datetime_timezone.utc)
    end_utc = start_utc + timedelta(minutes=duration_minutes)
    mentor_timezone = ZoneInfo(profile.timezone)
    local_start = start_utc.astimezone(mentor_timezone)
    local_end = end_utc.astimezone(mentor_timezone)
    if local_start.date() != local_end.date():
        return False

    return WeeklyAvailability.objects.filter(
        profile=profile,
        weekday=local_start.weekday(),
        start_time__lte=local_start.time().replace(tzinfo=None),
        end_time__gte=local_end.time().replace(tzinfo=None),
    ).exists()


def _has_session_conflict(user, start, duration_minutes):
    start_utc = start.astimezone(datetime_timezone.utc)
    end_utc = start_utc + timedelta(minutes=duration_minutes)
    potential_conflicts = SessionBooking.objects.filter(
        Q(learner=user) | Q(mentor=user),
        status__in=[SessionBooking.PENDING, SessionBooking.ACCEPTED],
        scheduled_for__gte=start_utc - timedelta(minutes=90),
        scheduled_for__lt=end_utc,
    ).values_list("scheduled_for", "duration_minutes")
    return any(
        existing_start + timedelta(minutes=existing_duration) > start_utc
        for existing_start, existing_duration in potential_conflicts
    )


@login_required
def book_session(request, user_id):
    skill_id = request.GET.get("skill")
    try:
        skill_id = int(skill_id)
    except (TypeError, ValueError):
        raise Http404("This skill is not available.")
    offering = get_object_or_404(
        SkillOffering.objects.select_related("user", "skill"),
        user_id=user_id,
        skill_id=skill_id,
    )
    if request.user == offering.user:
        messages.error(request, "You cannot book a session with yourself.")
        return redirect("mentor-detail", user_id=user_id)
    learner_profile, _ = Profile.objects.get_or_create(user=request.user)
    mentor_profile, _ = Profile.objects.get_or_create(user=offering.user)
    availability_slots = mentor_profile.weekly_availability.all()
    form = BookingForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            learner = User.objects.select_for_update().get(pk=request.user.pk)
            mentor_profile = Profile.objects.select_for_update().get(pk=mentor_profile.pk)
            booking = form.save(commit=False)
            if not WeeklyAvailability.objects.filter(profile=mentor_profile).exists():
                form.add_error(None, "This mentor has not set weekly availability yet.")
            elif not _fits_weekly_availability(
                booking.scheduled_for,
                booking.duration_minutes,
                mentor_profile,
            ):
                form.add_error(
                    "scheduled_for",
                    "Choose a time that fits one of the mentor's weekly availability slots.",
                )
            elif _has_session_conflict(
                learner,
                booking.scheduled_for,
                booking.duration_minutes,
            ) or _has_session_conflict(
                offering.user,
                booking.scheduled_for,
                booking.duration_minutes,
            ):
                form.add_error(
                    "scheduled_for",
                    "You or the mentor already has a pending or accepted session at that time.",
                )
            elif SkillCreditTransaction.balance_for(learner) < 1:
                form.add_error(None, "You need 1 skill-swap credit to request a session.")
            else:
                booking.learner = learner
                booking.mentor = offering.user
                booking.skill = offering.skill
                booking.save()
                SkillCreditTransaction.objects.create(
                    user=learner,
                    booking=booking,
                    transaction_type=SkillCreditTransaction.SPENT,
                    amount=-1,
                )
                messages.success(request, "Session request sent. 1 skill-swap credit was used.")
                return redirect("sessions")
    return render(
        request,
        "exchange/booking_form.html",
        {
            "form": form,
            "offering": offering,
            "availability_slots": availability_slots,
            "mentor_timezone": mentor_profile.timezone,
            "learner_timezone": learner_profile.timezone,
        },
    )


@login_required
def sessions(request):
    bookings = (
        SessionBooking.objects.filter(Q(learner=request.user) | Q(mentor=request.user))
        .select_related("learner", "mentor", "skill")
        .prefetch_related("review")
    )
    return render(request, "exchange/sessions.html", {"bookings": bookings})


@login_required
def session_calendar(request):
    current_month = timezone.localdate().replace(day=1)
    try:
        year = int(request.GET.get("year", current_month.year))
        month = int(request.GET.get("month", current_month.month))
        first_day = date(year, month, 1)
    except (TypeError, ValueError):
        raise Http404("This calendar month is not available.")

    try:
        next_month = date(year + (month // 12), month % 12 + 1, 1)
    except ValueError:
        raise Http404("This calendar month is not available.")
    start = timezone.make_aware(datetime.combine(first_day, time.min))
    end = timezone.make_aware(datetime.combine(next_month, time.min))
    bookings = (
        SessionBooking.objects.filter(
            Q(learner=request.user) | Q(mentor=request.user),
            scheduled_for__gte=start,
            scheduled_for__lt=end,
        )
        .exclude(status__in=[SessionBooking.CANCELLED, SessionBooking.DECLINED])
        .select_related("learner", "mentor", "skill")
        .order_by("scheduled_for")
    )
    bookings_by_day = {}
    for booking in bookings:
        local_day = timezone.localtime(booking.scheduled_for).date()
        bookings_by_day.setdefault(local_day, []).append(booking)

    weeks = [
        [
            {
                "date": day,
                "in_month": day.month == month,
                "bookings": bookings_by_day.get(day, []),
            }
            for day in week
        ]
        for week in calendar_module.Calendar(firstweekday=0).monthdatescalendar(year, month)
    ]
    previous_month = first_day - timedelta(days=1)
    return render(
        request,
        "exchange/session_calendar.html",
        {
            "weeks": weeks,
            "month": first_day,
            "previous_month": previous_month,
            "next_month": next_month,
            "today": timezone.localdate(),
        },
    )


@login_required
@transaction.atomic
def session_action(request, booking_id):
    if request.method != "POST":
        return redirect("sessions")
    booking = get_object_or_404(
        SessionBooking.objects.select_for_update(),
        pk=booking_id,
    )
    action = request.POST.get("action")
    allowed = {
        "accept": (booking.mentor_id == request.user.id and booking.status == SessionBooking.PENDING, SessionBooking.ACCEPTED),
        "decline": (booking.mentor_id == request.user.id and booking.status == SessionBooking.PENDING, SessionBooking.DECLINED),
        "complete": (booking.mentor_id == request.user.id and booking.status == SessionBooking.ACCEPTED, SessionBooking.COMPLETED),
        "cancel": (
            request.user.id in (booking.learner_id, booking.mentor_id)
            and booking.status in (SessionBooking.PENDING, SessionBooking.ACCEPTED),
            SessionBooking.CANCELLED,
        ),
    }
    if action not in allowed or not allowed[action][0]:
        messages.error(request, "That session action is not available.")
    else:
        booking.status = allowed[action][1]
        booking.save(update_fields=["status"])
        if action in ("decline", "cancel"):
            was_charged = SkillCreditTransaction.objects.filter(
                user_id=booking.learner_id,
                booking=booking,
                transaction_type=SkillCreditTransaction.SPENT,
            ).exists()
            if was_charged:
                learner = User.objects.select_for_update().get(pk=booking.learner_id)
                SkillCreditTransaction.objects.get_or_create(
                    booking=booking,
                    transaction_type=SkillCreditTransaction.REFUNDED,
                    defaults={"user": learner, "amount": 1},
                )
        elif action == "complete":
            mentor = User.objects.select_for_update().get(pk=booking.mentor_id)
            SkillCreditTransaction.objects.get_or_create(
                booking=booking,
                transaction_type=SkillCreditTransaction.EARNED,
                defaults={"user": mentor, "amount": 1},
            )
        messages.success(request, f"Session {booking.get_status_display().lower()}.")
    return redirect("sessions")


@login_required
def credits(request):
    credit_transactions = (
        SkillCreditTransaction.objects.filter(user=request.user)
        .select_related("booking__skill", "booking__learner", "booking__mentor")[:50]
    )
    return render(
        request,
        "exchange/credits.html",
        {"credit_transactions": credit_transactions},
    )


@login_required
def study_groups(request):
    form = StudyGroupForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            group = form.save(commit=False)
            group.host = request.user
            group.save()
            StudyGroupInvitation.objects.bulk_create(
                [
                    StudyGroupInvitation(group=group, user=invitee)
                    for invitee in form.cleaned_data["invitees"]
                ]
            )
        messages.success(request, "Your study group was created and invitations were sent.")
        return redirect("study-groups")

    groups = list(
        StudyGroup.objects.filter(
            Q(host=request.user)
            | Q(
                invitations__user=request.user,
                invitations__status__in=[
                    StudyGroupInvitation.PENDING,
                    StudyGroupInvitation.ACCEPTED,
                ],
            )
        )
        .select_related("host")
        .prefetch_related("invitations__user")
        .distinct()
    )
    for group in groups:
        invitations = list(group.invitations.all())
        group.invitation_list = invitations
        group.viewer_invitation = next(
            (invitation for invitation in invitations if invitation.user_id == request.user.pk),
            None,
        )
        group.participant_count = 1 + sum(
            invitation.status == StudyGroupInvitation.ACCEPTED
            for invitation in invitations
        )
    return render(
        request,
        "exchange/study_groups.html",
        {"form": form, "groups": groups},
    )


@login_required
@require_POST
@transaction.atomic
def study_group_invitation_action(request, invitation_id):
    invitation = get_object_or_404(
        StudyGroupInvitation.objects.select_related("group"),
        pk=invitation_id,
        user=request.user,
    )
    group = StudyGroup.objects.select_for_update().get(pk=invitation.group_id)
    invitation = StudyGroupInvitation.objects.select_for_update().get(pk=invitation.pk)
    action = request.POST.get("action")

    if group.status != StudyGroup.SCHEDULED or invitation.status != StudyGroupInvitation.PENDING:
        messages.error(request, "That study group invitation is no longer available.")
    elif action == "accept":
        accepted_count = StudyGroupInvitation.objects.filter(
            group=group,
            status=StudyGroupInvitation.ACCEPTED,
        ).count()
        if group.scheduled_for <= timezone.now():
            messages.error(request, "This study group has already started.")
        elif accepted_count + 1 >= StudyGroup.MAX_PARTICIPANTS:
            messages.error(request, "This study group is full.")
        else:
            invitation.status = StudyGroupInvitation.ACCEPTED
            invitation.responded_at = timezone.now()
            invitation.save(update_fields=["status", "responded_at"])
            messages.success(request, "You joined the study group.")
    elif action == "decline":
        invitation.status = StudyGroupInvitation.DECLINED
        invitation.responded_at = timezone.now()
        invitation.save(update_fields=["status", "responded_at"])
        messages.success(request, "Study group invitation declined.")
    else:
        messages.error(request, "Choose whether to accept or decline the invitation.")
    return redirect("study-groups")


@login_required
@require_POST
@transaction.atomic
def cancel_study_group(request, group_id):
    group = get_object_or_404(
        StudyGroup.objects.select_for_update(),
        pk=group_id,
        host=request.user,
    )
    if group.status != StudyGroup.SCHEDULED:
        messages.error(request, "This study group is already cancelled.")
    else:
        group.status = StudyGroup.CANCELLED
        group.save(update_fields=["status"])
        messages.success(request, "Study group cancelled.")
    return redirect("study-groups")


@login_required
def review_session(request, booking_id):
    booking = get_object_or_404(SessionBooking, pk=booking_id, learner=request.user)
    if booking.status != SessionBooking.COMPLETED:
        messages.error(request, "You can review a session after it is completed.")
        return redirect("sessions")
    if hasattr(booking, "review"):
        messages.info(request, "You have already reviewed this session.")
        return redirect("sessions")
    form = SessionReviewForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        review = form.save(commit=False)
        review.booking = booking
        review.save()
        messages.success(request, "Thanks for sharing your feedback.")
        return redirect("sessions")
    return render(request, "exchange/review_form.html", {"form": form, "booking": booking})


@login_required
def goals(request):
    form = LearningGoalForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        goal = form.save(commit=False)
        goal.user = request.user
        goal.save()
        messages.success(request, "Learning goal added.")
        return redirect("goals")
    user_goals = LearningGoal.objects.filter(user=request.user).select_related("skill")
    return render(request, "exchange/goals.html", {"form": form, "goals": user_goals})


def _sync_learning_goal_progress(goal):
    milestone_count = LearningMilestone.objects.filter(goal=goal).count()
    if not milestone_count:
        goal.progress = 0
    else:
        completed_count = LearningMilestone.objects.filter(
            goal=goal,
            is_complete=True,
        ).count()
        goal.progress = completed_count * 100 // milestone_count
    goal.save(update_fields=["progress"])


@login_required
def learning_path(request, goal_id):
    goal = get_object_or_404(
        LearningGoal.objects.select_related("skill"),
        pk=goal_id,
        user=request.user,
    )
    form = LearningMilestoneForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            goal = LearningGoal.objects.select_for_update().get(
                pk=goal.pk,
                user=request.user,
            )
            next_position = (
                LearningMilestone.objects.filter(goal=goal).aggregate(
                    max_position=Max("position")
                )["max_position"]
                or 0
            ) + 1
            milestone = form.save(commit=False)
            milestone.goal = goal
            milestone.position = next_position
            milestone.save()
            _sync_learning_goal_progress(goal)
        messages.success(request, "Milestone added to your learning path.")
        return redirect("learning-path", goal_id=goal.pk)

    milestones = list(goal.milestones.all())
    completed_milestones = sum(milestone.is_complete for milestone in milestones)
    path_progress = (
        completed_milestones * 100 // len(milestones)
        if milestones
        else goal.progress
    )
    mentors = (
        SkillOffering.objects.filter(skill=goal.skill, user__is_active=True)
        .exclude(user=request.user)
        .select_related("user")
        .annotate(rating=Avg("user__mentoring_sessions__review__rating"))
        .order_by("-rating", "user__username")[:5]
    )
    resources = LearningResource.objects.filter(
        skill=goal.skill,
        is_active=True,
    )
    return render(
        request,
        "exchange/learning_path.html",
        {
            "goal": goal,
            "form": form,
            "milestones": milestones,
            "completed_milestones": completed_milestones,
            "path_progress": path_progress,
            "mentors": mentors,
            "resources": resources,
        },
    )


@login_required
@require_POST
@transaction.atomic
def toggle_learning_milestone(request, goal_id, milestone_id):
    goal = get_object_or_404(
        LearningGoal.objects.select_for_update(),
        pk=goal_id,
        user=request.user,
    )
    milestone = get_object_or_404(
        LearningMilestone.objects.select_for_update(),
        pk=milestone_id,
        goal=goal,
    )
    milestone.is_complete = not milestone.is_complete
    milestone.save(update_fields=["is_complete"])
    _sync_learning_goal_progress(goal)
    messages.success(request, "Milestone progress updated.")
    return redirect("learning-path", goal_id=goal.pk)


@login_required
@require_POST
@transaction.atomic
def delete_learning_milestone(request, goal_id, milestone_id):
    goal = get_object_or_404(
        LearningGoal.objects.select_for_update(),
        pk=goal_id,
        user=request.user,
    )
    milestone = get_object_or_404(
        LearningMilestone.objects.select_for_update(),
        pk=milestone_id,
        goal=goal,
    )
    milestone.delete()
    _sync_learning_goal_progress(goal)
    messages.success(request, "Milestone removed from your learning path.")
    return redirect("learning-path", goal_id=goal.pk)


@login_required
def edit_goal(request, goal_id):
    goal = get_object_or_404(LearningGoal, pk=goal_id, user=request.user)
    form = LearningGoalForm(request.POST or None, instance=goal)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Learning goal updated.")
        return redirect("goals")
    return render(request, "exchange/goal_edit.html", {"form": form, "goal": goal})


@login_required
@require_POST
def delete_goal(request, goal_id):
    goal = get_object_or_404(LearningGoal, pk=goal_id, user=request.user)
    goal.delete()
    messages.success(request, "Learning goal removed.")
    return redirect("goals")


@login_required
def profile(request):
    profile_obj, _ = Profile.objects.get_or_create(user=request.user)
    form = ProfileForm(request.POST or None, request.FILES or None, instance=profile_obj)
    availability_form = WeeklyAvailabilityForm(profile=profile_obj)
    old_photo_name = profile_obj.profile_photo.name
    old_photo_storage = profile_obj.profile_photo.storage
    if request.method == "POST" and form.is_valid():
        profile_obj = form.save(commit=False)
        if form.cleaned_data["clear_profile_photo"]:
            profile_obj.profile_photo = ""
        profile_obj.save()
        form.save_m2m()
        if old_photo_name and old_photo_name != profile_obj.profile_photo.name:
            old_photo_storage.delete(old_photo_name)
        selected_skills = form.cleaned_data["teaching_skills"]
        SkillOffering.objects.filter(user=request.user).exclude(skill__in=selected_skills).delete()
        existing_ids = set(
            SkillOffering.objects.filter(user=request.user).values_list("skill_id", flat=True)
        )
        SkillOffering.objects.bulk_create(
            [
                SkillOffering(user=request.user, skill=skill)
                for skill in selected_skills
                if skill.pk not in existing_ids
            ]
        )
        messages.success(request, "Your profile has been saved.")
        return redirect("dashboard")
    return render(
        request,
        "exchange/profile.html",
        {
            "form": form,
            "profile": profile_obj,
            "availability_form": availability_form,
            "availability_slots": profile_obj.weekly_availability.all(),
        },
    )


@login_required
@require_POST
def add_weekly_availability(request):
    profile_obj, _ = Profile.objects.get_or_create(user=request.user)
    with transaction.atomic():
        profile_obj = Profile.objects.select_for_update().get(pk=profile_obj.pk)
        form = WeeklyAvailabilityForm(request.POST, profile=profile_obj)
        if form.is_valid():
            slot = form.save(commit=False)
            slot.profile = profile_obj
            slot.save()
            messages.success(request, "Weekly availability added.")
        else:
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, str(error))
    return redirect("profile")


@login_required
@require_POST
def delete_weekly_availability(request, slot_id):
    slot = get_object_or_404(
        WeeklyAvailability.objects.select_related("profile"),
        pk=slot_id,
        profile__user=request.user,
    )
    with transaction.atomic():
        Profile.objects.select_for_update().get(pk=slot.profile_id)
        slot.delete()
    messages.success(request, "Weekly availability removed.")
    return redirect("profile")


@login_required
def profile_photo(request, user_id):
    profile_obj = get_object_or_404(Profile, user_id=user_id)
    if not profile_obj.profile_photo:
        raise Http404("This profile has no photo.")

    content_type, _ = mimetypes.guess_type(profile_obj.profile_photo.name)
    if content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise Http404("This profile photo type is not supported.")

    response = FileResponse(
        profile_obj.profile_photo.open("rb"),
        content_type=content_type,
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
def chat_home(request):
    memberships = Q(participant_one=request.user) | Q(participant_two=request.user)
    conversations = ChatConversation.objects.filter(memberships).select_related(
        "participant_one", "participant_two", "requested_by"
    )
    search_query = request.GET.get("q", "").strip()
    student_results = User.objects.none()
    if search_query:
        student_results = (
            User.objects.filter(is_active=True)
            .exclude(pk=request.user.pk)
            .filter(
                Q(username__icontains=search_query)
                | Q(first_name__icontains=search_query)
            )
            .order_by("first_name", "username")[:10]
        )
    incoming_requests = list(
        conversations.filter(status=ChatConversation.PENDING).exclude(requested_by=request.user)
    )
    sent_requests = list(
        conversations.filter(
            status=ChatConversation.PENDING,
            requested_by=request.user,
        )
    )
    active_conversations = list(
        conversations.filter(status=ChatConversation.ACCEPTED).annotate(
            unread_count=Count(
                "chat_messages",
                filter=Q(chat_messages__read_at__isnull=True)
                & ~Q(chat_messages__sender=request.user),
            )
        )
    )
    for chat in incoming_requests + sent_requests + active_conversations:
        chat.chat_other_user = chat.other_participant(request.user)
    return render(
        request,
        "exchange/chat_list.html",
        {
            "search_query": search_query,
            "student_results": student_results,
            "incoming_requests": incoming_requests,
            "sent_requests": sent_requests,
            "conversations": active_conversations,
        },
    )


@login_required
def connections(request):
    memberships = Q(participant_one=request.user) | Q(participant_two=request.user)
    conversations = ChatConversation.objects.filter(memberships).select_related(
        "participant_one", "participant_two", "requested_by"
    )
    incoming_requests = list(
        conversations.filter(status=ChatConversation.PENDING).exclude(requested_by=request.user)
    )
    sent_requests = list(
        conversations.filter(status=ChatConversation.PENDING, requested_by=request.user)
    )
    active_conversations = list(
        conversations.filter(status=ChatConversation.ACCEPTED).annotate(
            unread_count=Count(
                "chat_messages",
                filter=Q(chat_messages__read_at__isnull=True)
                & ~Q(chat_messages__sender=request.user),
            )
        )
    )

    for conversation in incoming_requests + sent_requests + active_conversations:
        conversation.chat_other_user = conversation.other_participant(request.user)

    search_query = request.GET.get("q", "").strip()
    student_results = []
    if search_query:
        student_results = list(
            User.objects.filter(is_active=True)
            .exclude(pk=request.user.pk)
            .filter(Q(username__icontains=search_query) | Q(first_name__icontains=search_query))
            .order_by("first_name", "username")[:10]
        )
        matching_conversations = conversations.filter(
            Q(participant_one=request.user, participant_two_id__in=[student.pk for student in student_results])
            | Q(participant_two=request.user, participant_one_id__in=[student.pk for student in student_results])
        )
        conversations_by_user_id = {
            conversation.other_participant(request.user).pk: conversation
            for conversation in matching_conversations
        }
        for student in student_results:
            student.connection = conversations_by_user_id.get(student.pk)

    return render(
        request,
        "exchange/connections.html",
        {
            "search_query": search_query,
            "student_results": student_results,
            "incoming_requests": incoming_requests,
            "sent_requests": sent_requests,
            "conversations": active_conversations,
        },
    )


@login_required
@require_POST
def request_chat(request, user_id):
    redirect_name = "connections" if request.POST.get("return_to") == "connections" else "chat-home"
    recipient = get_object_or_404(User, pk=user_id, is_active=True)
    if recipient == request.user:
        messages.error(request, "You cannot request a chat with yourself.")
        return redirect(redirect_name)

    participant_one_id, participant_two_id = sorted((request.user.pk, recipient.pk))
    conversation, created = ChatConversation.objects.get_or_create(
        participant_one_id=participant_one_id,
        participant_two_id=participant_two_id,
        defaults={"requested_by": request.user},
    )
    if not created and conversation.status == ChatConversation.DECLINED:
        conversation.requested_by = request.user
        conversation.status = ChatConversation.PENDING
        conversation.save(update_fields=["requested_by", "status", "updated_at"])
        messages.success(request, f"Your chat request was sent to {recipient.first_name or recipient.username}.")
    elif conversation.status == ChatConversation.ACCEPTED:
        messages.info(request, "You already have an accepted chat with this student.")
        if redirect_name == "connections":
            return redirect(redirect_name)
        return redirect("chat-conversation", conversation_id=conversation.pk)
    elif created:
        messages.success(request, f"Your chat request was sent to {recipient.first_name or recipient.username}.")
    else:
        messages.info(request, "A chat request is already waiting for a response.")
    return redirect(redirect_name)


@login_required
@require_POST
def chat_request_action(request, conversation_id):
    redirect_name = "connections" if request.POST.get("return_to") == "connections" else "chat-home"
    conversation = get_object_or_404(
        ChatConversation.objects.filter(
            Q(participant_one=request.user) | Q(participant_two=request.user)
        ),
        pk=conversation_id,
    )
    action = request.POST.get("action")
    if conversation.status != ChatConversation.PENDING or conversation.requested_by_id == request.user.pk:
        messages.error(request, "This chat request is not available to respond to.")
    elif action == "accept":
        conversation.status = ChatConversation.ACCEPTED
        conversation.save(update_fields=["status", "updated_at"])
        messages.success(request, "Chat request accepted.")
    elif action == "decline":
        conversation.status = ChatConversation.DECLINED
        conversation.save(update_fields=["status", "updated_at"])
        messages.success(request, "Chat request declined.")
    else:
        messages.error(request, "Choose whether to accept or decline the request.")
    return redirect(redirect_name)


@login_required
def chat_conversation(request, conversation_id):
    conversation = get_object_or_404(
        ChatConversation.objects.filter(
            Q(participant_one=request.user) | Q(participant_two=request.user)
        ).select_related("participant_one", "participant_two", "requested_by"),
        pk=conversation_id,
    )
    if conversation.status != ChatConversation.ACCEPTED:
        if request.method == "POST":
            return HttpResponseForbidden("The chat request must be accepted before sending messages.")
        return render(
            request,
            "exchange/chat_conversation.html",
            {
                "conversation": conversation,
                "other_user": conversation.other_participant(request.user),
                "pending_viewer_is_requester": conversation.requested_by_id == request.user.pk,
            },
        )

    form = ChatMessageForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        chat_message = form.save(commit=False)
        chat_message.conversation = conversation
        chat_message.sender = request.user
        attachment = form.cleaned_data.get("attachment")
        if attachment:
            chat_message.attachment_name = attachment.name
        chat_message.save()
        conversation.save(update_fields=["updated_at"])
        return redirect("chat-conversation", conversation_id=conversation.pk)

    chat_messages = list(
        conversation.chat_messages.select_related("sender").order_by("-created_at", "-id")[:100]
    )
    chat_messages.reverse()
    conversation.chat_messages.filter(read_at__isnull=True).exclude(sender=request.user).update(
        read_at=timezone.now()
    )
    return render(
        request,
        "exchange/chat_conversation.html",
        {
            "conversation": conversation,
            "other_user": conversation.other_participant(request.user),
            "chat_messages": chat_messages,
            "last_message_id": conversation.chat_messages.order_by("-pk").values_list("pk", flat=True).first() or 0,
            "form": form,
        },
    )


@login_required
@require_GET
def chat_updates(request, conversation_id):
    conversation = get_object_or_404(
        ChatConversation.objects.filter(
            Q(participant_one=request.user) | Q(participant_two=request.user),
            status=ChatConversation.ACCEPTED,
        ),
        pk=conversation_id,
    )
    try:
        after_id = int(request.GET.get("after", "0"))
    except ValueError:
        return HttpResponseBadRequest("Invalid message cursor.")
    if after_id < 0:
        return HttpResponseBadRequest("Invalid message cursor.")

    new_messages = list(
        conversation.chat_messages.filter(pk__gt=after_id)
        .select_related("sender")
        .order_by("pk")[:100]
    )
    incoming_ids = [
        message.pk for message in new_messages if message.sender_id != request.user.pk
    ]
    if incoming_ids:
        ChatMessage.objects.filter(pk__in=incoming_ids, read_at__isnull=True).update(
            read_at=timezone.now()
        )

    response = JsonResponse(
        {
            "messages": [
                {
                    "id": message.pk,
                    "sender_id": message.sender_id,
                    "sender_name": message.sender.first_name or message.sender.username,
                    "created_at": date_format(timezone.localtime(message.created_at), "M j, g:i A"),
                    "text": message.text,
                    "attachment_name": message.attachment_name,
                    "attachment_url": (
                        reverse("chat-attachment", args=[message.pk])
                        if message.attachment
                        else ""
                    ),
                }
                for message in new_messages
            ],
            "last_id": new_messages[-1].pk if new_messages else after_id,
            "unread_count": ChatMessage.objects.filter(
                Q(conversation__participant_one=request.user)
                | Q(conversation__participant_two=request.user),
                conversation__status=ChatConversation.ACCEPTED,
                read_at__isnull=True,
            )
            .exclude(sender=request.user)
            .count(),
        }
    )
    response["Cache-Control"] = "no-store"
    return response


@login_required
def chat_attachment(request, message_id):
    chat_message = get_object_or_404(
        ChatMessage.objects.filter(
            Q(conversation__participant_one=request.user)
            | Q(conversation__participant_two=request.user),
            conversation__status=ChatConversation.ACCEPTED,
        ).select_related("conversation"),
        pk=message_id,
    )
    if not chat_message.attachment:
        raise Http404("This message has no attachment.")
    filename = get_valid_filename(
        chat_message.attachment_name or Path(chat_message.attachment.name).name
    ) or "attachment"
    response = FileResponse(
        chat_message.attachment.open("rb"),
        as_attachment=True,
        filename=filename,
        content_type="application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
