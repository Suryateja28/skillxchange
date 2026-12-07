from datetime import datetime, time, timedelta, timezone as datetime_timezone
from io import BytesIO, StringIO
import tempfile
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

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
    Skill,
    SkillCreditTransaction,
    SkillOffering,
    StudyGroup,
    StudyGroupInvitation,
    WeeklyAvailability,
)

class SkillExchangeFlowTests(TestCase):
    def setUp(self):
        self.skill, _ = Skill.objects.get_or_create(name="Python", defaults={"category": "Technology"})
        self.mentor = User.objects.create_user(username="mentor", password="test-pass-123")
        self.learner = User.objects.create_user(username="learner", password="test-pass-123")
        self.other_user = User.objects.create_user(username="other", password="test-pass-123")
        Profile.objects.create(user=self.mentor, bio="I enjoy teaching Python.")
        Profile.objects.create(user=self.learner)
        SkillOffering.objects.create(user=self.mentor, skill=self.skill)
        mentor_profile = Profile.objects.get(user=self.mentor)
        for weekday, _ in WeeklyAvailability.WEEKDAY_CHOICES:
            WeeklyAvailability.objects.create(
                profile=mentor_profile,
                weekday=weekday,
                start_time=time(0, 0),
                end_time=time(23, 59),
            )
        media_directory = tempfile.TemporaryDirectory()
        self.addCleanup(media_directory.cleanup)
        media_settings = override_settings(MEDIA_ROOT=media_directory.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)

    def create_booking(self):
        return SessionBooking.objects.create(
            learner=self.learner,
            mentor=self.mentor,
            skill=self.skill,
            scheduled_for=timezone.now() + timedelta(days=2),
        )

    def earn_credit(self, user):
        learner = self.other_user if user != self.other_user else self.learner
        booking = SessionBooking.objects.create(
            learner=learner,
            mentor=user,
            skill=self.skill,
            scheduled_for=timezone.now() + timedelta(days=2),
            status=SessionBooking.ACCEPTED,
        )
        self.client.force_login(user)
        response = self.client.post(
            reverse("session-action", args=[booking.pk]),
            {"action": "complete"},
        )
        self.assertRedirects(response, reverse("sessions"))
        return booking

    def request_session(self, learner, days=3, hour=12):
        self.client.force_login(learner)
        scheduled_for = (
            timezone.localdate() + timedelta(days=days)
        ).strftime("%Y-%m-%d") + f"T{hour:02d}:00"
        return self.client.post(
            f"{reverse('book-session', args=[self.mentor.pk])}?skill={self.skill.pk}",
            {
                "scheduled_for": scheduled_for,
                "duration_minutes": "60",
                "agenda": "Practice together",
            },
        )

    @staticmethod
    def create_profile_photo(name, color):
        image_buffer = BytesIO()
        Image.new("RGB", (4, 4), color=color).save(image_buffer, format="PNG")
        return SimpleUploadedFile(name, image_buffer.getvalue(), content_type="image/png")

    def test_mentor_controls_session_status_and_learner_can_review_completed_session(self):
        booking = self.create_booking()

        self.client.force_login(self.learner)
        self.client.post(reverse("session-action", args=[booking.pk]), {"action": "accept"})
        booking.refresh_from_db()
        self.assertEqual(booking.status, SessionBooking.PENDING)

        self.client.force_login(self.mentor)
        self.client.post(reverse("session-action", args=[booking.pk]), {"action": "accept"})
        booking.refresh_from_db()
        self.assertEqual(booking.status, SessionBooking.ACCEPTED)
        self.client.post(reverse("session-action", args=[booking.pk]), {"action": "complete"})
        booking.refresh_from_db()
        self.assertEqual(booking.status, SessionBooking.COMPLETED)
        self.assertEqual(SkillCreditTransaction.balance_for(self.mentor), 1)
        self.assertEqual(SkillCreditTransaction.balance_for(self.learner), 0)
        self.client.post(reverse("session-action", args=[booking.pk]), {"action": "complete"})
        self.assertEqual(SkillCreditTransaction.objects.filter(booking=booking).count(), 1)

        self.client.force_login(self.mentor)
        response = self.client.get(reverse("sessions"))
        self.assertContains(response, 'class="session-list sessions-page-list"')
        self.assertContains(response, self.learner.username)
        self.assertNotContains(response, "Leave feedback")

        self.client.force_login(self.learner)
        response = self.client.post(
            reverse("review-session", args=[booking.pk]),
            {"rating": "5", "comment": "Super helpful."},
        )
        self.assertRedirects(response, reverse("sessions"))
        self.assertEqual(SessionReview.objects.get(booking=booking).rating, 5)

    def test_calendar_shows_only_the_signed_in_users_sessions(self):
        booking = self.create_booking()
        booking.status = SessionBooking.ACCEPTED
        booking.scheduled_for = timezone.now() + timedelta(days=7)
        booking.save(update_fields=["status", "scheduled_for"])
        scheduled_month = timezone.localtime(booking.scheduled_for)
        calendar_url = reverse("session-calendar")

        self.client.force_login(self.learner)
        response = self.client.get(
            calendar_url,
            {"year": scheduled_month.year, "month": scheduled_month.month},
        )

        self.assertContains(response, self.skill.name)
        self.assertContains(response, reverse("sessions"))

        self.client.force_login(self.other_user)
        response = self.client.get(
            calendar_url,
            {"year": scheduled_month.year, "month": scheduled_month.month},
        )
        self.assertNotContains(response, self.skill.name)
        self.assertEqual(
            self.client.get(calendar_url, {"year": 2026, "month": 13}).status_code,
            404,
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_session_reminders_use_each_participants_timezone_and_send_privately_once(self):
        self.learner.email = "learner@example.com"
        self.learner.save(update_fields=["email"])
        self.mentor.email = "mentor@example.com"
        self.mentor.save(update_fields=["email"])
        Profile.objects.filter(user=self.learner).update(timezone="America/New_York")
        Profile.objects.filter(user=self.mentor).update(timezone="Asia/Kolkata")

        accepted_booking = self.create_booking()
        accepted_booking.status = SessionBooking.ACCEPTED
        accepted_booking.scheduled_for = timezone.now() + timedelta(hours=23, minutes=30)
        accepted_booking.save(update_fields=["status", "scheduled_for"])
        pending_booking = self.create_booking()
        pending_booking.scheduled_for = accepted_booking.scheduled_for
        pending_booking.save(update_fields=["scheduled_for"])

        command_output = StringIO()
        call_command("send_session_reminders", stdout=command_output)

        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[0].to, ["learner@example.com"])
        self.assertEqual(mail.outbox[1].to, ["mentor@example.com"])
        self.assertIn("24 hours", mail.outbox[0].subject)
        self.assertIn("America/New_York", mail.outbox[0].body)
        self.assertIn("Asia/Kolkata", mail.outbox[1].body)
        accepted_booking.refresh_from_db()
        pending_booking.refresh_from_db()
        self.assertIsNotNone(accepted_booking.reminder_sent_at)
        self.assertIsNotNone(accepted_booking.learner_reminder_sent_at)
        self.assertIsNotNone(accepted_booking.mentor_reminder_sent_at)
        self.assertIsNone(pending_booking.reminder_sent_at)

        call_command("send_session_reminders", stdout=StringIO())
        self.assertEqual(len(mail.outbox), 2)

    def test_booking_requires_one_credit_and_records_spend(self):
        response = self.request_session(self.learner)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You need 1 skill-swap credit")
        self.assertFalse(
            SessionBooking.objects.filter(learner=self.learner, mentor=self.mentor).exists()
        )

        self.earn_credit(self.learner)
        self.assertEqual(SkillCreditTransaction.balance_for(self.learner), 1)
        response = self.request_session(self.learner)

        self.assertRedirects(response, reverse("sessions"))
        booking = SessionBooking.objects.get(learner=self.learner, mentor=self.mentor)
        self.assertEqual(SkillCreditTransaction.balance_for(self.learner), 0)
        self.assertTrue(
            SkillCreditTransaction.objects.filter(
                user=self.learner,
                booking=booking,
                transaction_type=SkillCreditTransaction.SPENT,
                amount=-1,
            ).exists()
        )
        response = self.client.get(reverse("credits"))
        self.assertContains(response, "Session requested")
        self.assertContains(response, "<strong>0</strong>", html=True)
        self.assertContains(response, "credits available")

    def test_credits_page_renders_welcome_credit_without_a_booking(self):
        SkillCreditTransaction.objects.create(
            user=self.learner,
            transaction_type=SkillCreditTransaction.WELCOME,
            amount=1,
        )
        self.client.force_login(self.learner)

        response = self.client.get(reverse("credits"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "credits-shell")
        self.assertContains(response, "Welcome credit")
        self.assertContains(response, "Welcome to SkillxChange")

    def test_booking_time_is_converted_between_learner_and_mentor_timezones(self):
        learner_profile = Profile.objects.get(user=self.learner)
        learner_profile.timezone = "America/New_York"
        learner_profile.save(update_fields=["timezone"])
        mentor_profile = Profile.objects.get(user=self.mentor)
        mentor_profile.timezone = "Asia/Kolkata"
        mentor_profile.save(update_fields=["timezone"])
        WeeklyAvailability.objects.filter(profile=mentor_profile).delete()

        learner_date = timezone.localdate() + timedelta(days=7)
        learner_time = datetime.combine(
            learner_date,
            time(7, 30),
            tzinfo=ZoneInfo("America/New_York"),
        )
        scheduled_for_utc = learner_time.astimezone(datetime_timezone.utc)
        mentor_time = scheduled_for_utc.astimezone(ZoneInfo("Asia/Kolkata"))
        WeeklyAvailability.objects.create(
            profile=mentor_profile,
            weekday=mentor_time.weekday(),
            start_time=time(16, 0),
            end_time=time(20, 0),
        )

        self.earn_credit(self.learner)
        self.client.force_login(self.learner)
        response = self.client.post(
            f"{reverse('book-session', args=[self.mentor.pk])}?skill={self.skill.pk}",
            {
                "scheduled_for": learner_time.strftime("%Y-%m-%dT%H:%M"),
                "duration_minutes": "60",
                "agenda": "Practice together",
            },
        )

        self.assertRedirects(response, reverse("sessions"))
        booking = SessionBooking.objects.get(learner=self.learner, mentor=self.mentor)
        self.assertEqual(booking.scheduled_for, scheduled_for_utc)

    def test_booking_outside_availability_is_rejected(self):
        self.earn_credit(self.learner)
        mentor_profile = Profile.objects.get(user=self.mentor)
        WeeklyAvailability.objects.filter(profile=mentor_profile).delete()
        weekday = (timezone.localdate() + timedelta(days=3)).weekday()
        WeeklyAvailability.objects.create(
            profile=mentor_profile,
            weekday=weekday,
            start_time=time(9, 0),
            end_time=time(10, 0),
        )

        response = self.request_session(self.learner, days=3, hour=12)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Choose a time that fits one of the mentor's weekly availability slots.",
            response.context["form"].errors["scheduled_for"],
        )
        self.assertFalse(
            SessionBooking.objects.filter(learner=self.learner, mentor=self.mentor).exists()
        )
        self.assertEqual(SkillCreditTransaction.balance_for(self.learner), 1)

    def test_pending_booking_reserves_time_for_both_participants(self):
        self.earn_credit(self.learner)
        self.assertRedirects(self.request_session(self.learner), reverse("sessions"))
        self.earn_credit(self.learner)

        response = self.request_session(self.learner)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already has a pending or accepted session")
        self.assertEqual(
            SessionBooking.objects.filter(learner=self.learner, mentor=self.mentor).count(),
            1,
        )
        self.assertEqual(SkillCreditTransaction.balance_for(self.learner), 1)

    def test_weekly_availability_rejects_overlaps_and_can_be_deleted(self):
        self.client.force_login(self.learner)
        add_url = reverse("availability-slot-add")
        response = self.client.post(
            add_url,
            {"weekday": "2", "start_time": "09:00", "end_time": "11:00"},
        )
        self.assertRedirects(response, reverse("profile"))
        slot = WeeklyAvailability.objects.get(profile__user=self.learner)

        response = self.client.post(
            add_url,
            {"weekday": "2", "start_time": "10:00", "end_time": "12:00"},
        )
        self.assertRedirects(response, reverse("profile"))
        self.assertEqual(WeeklyAvailability.objects.filter(profile__user=self.learner).count(), 1)

        response = self.client.post(reverse("availability-slot-delete", args=[slot.pk]))
        self.assertRedirects(response, reverse("profile"))
        self.assertFalse(WeeklyAvailability.objects.filter(pk=slot.pk).exists())

    def test_profile_timezone_can_be_updated(self):
        self.client.force_login(self.learner)

        response = self.client.post(reverse("profile"), {"timezone": "Asia/Kolkata"})

        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(Profile.objects.get(user=self.learner).timezone, "Asia/Kolkata")

    def test_declined_and_cancelled_bookings_refund_the_learner(self):
        self.earn_credit(self.learner)
        self.earn_credit(self.learner)
        self.assertRedirects(self.request_session(self.learner, days=3), reverse("sessions"))
        self.assertRedirects(self.request_session(self.learner, days=4), reverse("sessions"))
        bookings = list(
            SessionBooking.objects.filter(learner=self.learner, mentor=self.mentor).order_by("id")
        )

        self.client.force_login(self.mentor)
        response = self.client.post(
            reverse("session-action", args=[bookings[0].pk]),
            {"action": "decline"},
        )
        self.assertRedirects(response, reverse("sessions"))

        self.client.force_login(self.learner)
        response = self.client.post(
            reverse("session-action", args=[bookings[1].pk]),
            {"action": "cancel"},
        )
        self.assertRedirects(response, reverse("sessions"))
        self.assertEqual(SkillCreditTransaction.balance_for(self.learner), 2)
        self.assertEqual(
            SkillCreditTransaction.objects.filter(
                user=self.learner,
                transaction_type=SkillCreditTransaction.REFUNDED,
            ).count(),
            2,
        )

    def test_study_group_invites_connected_peers_and_acceptance_is_private(self):
        self.create_chat()
        self.client.force_login(self.learner)
        response = self.client.get(reverse("study-groups"))
        self.assertContains(response, "Use the month selector or arrows")
        scheduled_for = timezone.localtime(
            timezone.now() + timedelta(days=90)
        ).strftime("%Y-%m-%dT%H:%M")
        response = self.client.post(
            reverse("study-groups"),
            {
                "topic": "Python exam practice",
                "description": "Review functions and data structures.",
                "scheduled_for": scheduled_for,
                "duration_minutes": "60",
                "invitees": [self.mentor.pk],
            },
        )

        self.assertRedirects(response, reverse("study-groups"))
        group = StudyGroup.objects.get(host=self.learner)
        self.assertGreater(group.scheduled_for, timezone.now() + timedelta(days=89))
        invitation = StudyGroupInvitation.objects.get(group=group, user=self.mentor)

        self.client.force_login(self.other_user)
        response = self.client.get(reverse("study-groups"))
        self.assertNotContains(response, "Python exam practice")

        self.client.force_login(self.mentor)
        response = self.client.get(reverse("study-groups"))
        self.assertContains(response, "Python exam practice")
        response = self.client.post(
            reverse("study-group-invitation-action", args=[invitation.pk]),
            {"action": "accept"},
        )
        self.assertRedirects(response, reverse("study-groups"))
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, StudyGroupInvitation.ACCEPTED)

        self.client.force_login(self.learner)
        response = self.client.post(
            reverse("cancel-study-group", args=[group.pk]),
        )
        self.assertRedirects(response, reverse("study-groups"))
        group.refresh_from_db()
        self.assertEqual(group.status, StudyGroup.CANCELLED)

    def test_study_group_invites_cannot_exceed_eight_participants(self):
        group = StudyGroup.objects.create(
            topic="Study group capacity",
            host=self.learner,
            scheduled_for=timezone.now() + timedelta(days=4),
        )
        for index in range(7):
            member = User.objects.create_user(username=f"group-member-{index}")
            StudyGroupInvitation.objects.create(
                group=group,
                user=member,
                status=StudyGroupInvitation.ACCEPTED,
            )
        invitation = StudyGroupInvitation.objects.create(group=group, user=self.mentor)

        self.client.force_login(self.mentor)
        response = self.client.post(
            reverse("study-group-invitation-action", args=[invitation.pk]),
            {"action": "accept"},
        )

        self.assertRedirects(response, reverse("study-groups"))
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, StudyGroupInvitation.PENDING)
        self.assertEqual(
            StudyGroupInvitation.objects.filter(
                group=group,
                status=StudyGroupInvitation.ACCEPTED,
            ).count(),
            StudyGroup.MAX_PARTICIPANTS - 1,
        )

    def test_private_learning_path_tracks_milestones_and_recommends_matches(self):
        goal = LearningGoal.objects.create(
            user=self.learner,
            skill=self.skill,
            progress=0,
            notes="Build confidence with Python.",
        )
        resource = LearningResource.objects.create(
            skill=self.skill,
            title="Python learning guide",
            description="A curated guide for learners.",
            url="https://example.com/python-guide",
        )
        unrelated_skill = Skill.objects.create(name="French")
        LearningResource.objects.create(
            skill=unrelated_skill,
            title="French learning guide",
            url="https://example.com/french-guide",
        )
        self.client.force_login(self.learner)

        response = self.client.get(reverse("learning-path", args=[goal.pk]))

        self.assertContains(response, "Python learning guide")
        self.assertContains(response, resource.url)
        self.assertContains(response, reverse("mentor-detail", args=[self.mentor.pk]))
        self.assertNotContains(response, "French learning guide")

        response = self.client.post(
            reverse("learning-path", args=[goal.pk]),
            {"title": "Review Python basics", "description": "Read and practice."},
        )
        self.assertRedirects(response, reverse("learning-path", args=[goal.pk]))
        milestone = LearningMilestone.objects.get(goal=goal)
        self.assertEqual(milestone.position, 1)

        response = self.client.post(
            reverse("toggle-learning-milestone", args=[goal.pk, milestone.pk]),
        )
        self.assertRedirects(response, reverse("learning-path", args=[goal.pk]))
        goal.refresh_from_db()
        self.assertEqual(goal.progress, 100)

        response = self.client.post(
            reverse("learning-path", args=[goal.pk]),
            {"title": "Build a small project", "description": ""},
        )
        self.assertRedirects(response, reverse("learning-path", args=[goal.pk]))
        goal.refresh_from_db()
        self.assertEqual(goal.progress, 50)

        self.client.force_login(self.mentor)
        response = self.client.get(reverse("learning-path", args=[goal.pk]))
        self.assertEqual(response.status_code, 404)

    def test_learner_cannot_review_incomplete_session(self):
        booking = self.create_booking()
        self.client.force_login(self.learner)

        response = self.client.post(
            reverse("review-session", args=[booking.pk]),
            {"rating": "5", "comment": "Not yet."},
        )

        self.assertRedirects(response, reverse("sessions"))
        self.assertFalse(SessionReview.objects.filter(booking=booking).exists())

    def test_goal_edit_is_limited_to_its_owner(self):
        goal = LearningGoal.objects.create(user=self.learner, skill=self.skill, progress=20)
        self.client.force_login(self.mentor)

        response = self.client.get(reverse("edit-goal", args=[goal.pk]))

        self.assertEqual(response.status_code, 404)

    def test_profile_can_add_teaching_skills(self):
        self.client.force_login(self.learner)

        response = self.client.post(
            reverse("profile"),
            {
                "bio": "Happy to help.",
                "location": "Campus",
                "availability": "Weekends",
                "teaching_skills": [self.skill.pk],
            },
        )

        self.assertRedirects(response, reverse("dashboard"))
        self.assertTrue(SkillOffering.objects.filter(user=self.learner, skill=self.skill).exists())

    def test_profile_photo_can_be_uploaded_replaced_and_removed_by_signed_in_members(self):
        self.client.force_login(self.learner)
        response = self.client.post(
            reverse("profile"),
            {
                "bio": "Happy to help.",
                "location": "Campus",
                "availability": "Weekends",
                "teaching_skills": [self.skill.pk],
                "profile_photo": self.create_profile_photo("first.png", (20, 80, 140)),
            },
        )

        self.assertRedirects(response, reverse("dashboard"))
        profile = Profile.objects.get(user=self.learner)
        first_photo_name = profile.profile_photo.name
        photo_storage = profile.profile_photo.storage
        self.assertTrue(first_photo_name)

        response = self.client.get(reverse("profile"))
        self.assertContains(response, reverse("profile-photo", args=[self.learner.pk]))

        self.client.force_login(self.mentor)
        response = self.client.get(reverse("profile-photo", args=[self.learner.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertTrue(b"".join(response.streaming_content))
        response.close()

        self.client.logout()
        response = self.client.get(reverse("profile-photo", args=[self.learner.pk]))
        self.assertEqual(response.status_code, 302)

        self.client.force_login(self.learner)
        response = self.client.post(
            reverse("profile"),
            {"profile_photo": self.create_profile_photo("second.png", (140, 80, 20))},
        )
        self.assertRedirects(response, reverse("dashboard"))
        profile.refresh_from_db()
        second_photo_name = profile.profile_photo.name
        self.assertNotEqual(second_photo_name, first_photo_name)
        self.assertFalse(
            photo_storage.exists(first_photo_name),
            f"Old photo remains in {photo_storage.location}; current storage is {profile.profile_photo.storage.location}.",
        )

        response = self.client.post(reverse("profile"), {"clear_profile_photo": "on"})
        self.assertRedirects(response, reverse("dashboard"))
        profile.refresh_from_db()
        self.assertFalse(profile.profile_photo)
        self.assertFalse(profile.profile_photo.storage.exists(second_photo_name))

    def test_profile_photo_rejects_non_image_files(self):
        self.client.force_login(self.learner)

        response = self.client.post(
            reverse("profile"),
            {"profile_photo": SimpleUploadedFile("avatar.svg", b"<svg></svg>")},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Profile.objects.get(user=self.learner).profile_photo)

    def create_chat(self, status=ChatConversation.ACCEPTED):
        participant_one, participant_two = sorted((self.learner, self.mentor), key=lambda user: user.pk)
        return ChatConversation.objects.create(
            participant_one=participant_one,
            participant_two=participant_two,
            requested_by=self.learner,
            status=status,
        )

    def test_chat_requires_request_acceptance_before_messages(self):
        self.client.force_login(self.learner)
        response = self.client.post(reverse("request-chat", args=[self.mentor.pk]))
        self.assertRedirects(response, reverse("chat-home"))
        conversation = ChatConversation.objects.get()
        self.assertEqual(conversation.status, ChatConversation.PENDING)

        response = self.client.post(
            reverse("chat-conversation", args=[conversation.pk]),
            {"text": "Can you help me with Python?"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(ChatMessage.objects.filter(conversation=conversation).exists())

        self.client.force_login(self.mentor)
        response = self.client.post(
            reverse("chat-request-action", args=[conversation.pk]),
            {"action": "accept"},
        )
        self.assertRedirects(response, reverse("chat-home"))
        conversation.refresh_from_db()
        self.assertEqual(conversation.status, ChatConversation.ACCEPTED)

    def test_chat_acceptance_is_only_allowed_for_the_requested_user(self):
        conversation = self.create_chat(status=ChatConversation.PENDING)
        self.client.force_login(self.learner)

        self.client.post(
            reverse("chat-request-action", args=[conversation.pk]),
            {"action": "accept"},
        )

        conversation.refresh_from_db()
        self.assertEqual(conversation.status, ChatConversation.PENDING)

    def test_chat_messages_can_include_private_file_downloads(self):
        conversation = self.create_chat()
        self.client.force_login(self.learner)
        response = self.client.post(
            reverse("chat-conversation", args=[conversation.pk]),
            {
                "text": "Here are my notes.",
                "attachment": SimpleUploadedFile(
                    "study notes.pdf",
                    b"%PDF sample content",
                    content_type="application/pdf",
                ),
            },
        )

        self.assertRedirects(response, reverse("chat-conversation", args=[conversation.pk]))
        chat_message = ChatMessage.objects.get(conversation=conversation)
        self.assertEqual(chat_message.attachment_name, "study_notes.pdf")

        response = self.client.get(reverse("chat-attachment", args=[chat_message.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertEqual(b"".join(response.streaming_content), b"%PDF sample content")

        self.client.force_login(self.other_user)
        response = self.client.get(reverse("chat-attachment", args=[chat_message.pk]))
        self.assertEqual(response.status_code, 404)

    def test_chat_rejects_executable_attachments(self):
        conversation = self.create_chat()
        self.client.force_login(self.learner)

        response = self.client.post(
            reverse("chat-conversation", args=[conversation.pk]),
            {
                "text": "Please check this file.",
                "attachment": SimpleUploadedFile("run-me.exe", b"not safe"),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This file type cannot be shared in chat.")
        self.assertFalse(ChatMessage.objects.filter(conversation=conversation).exists())

    def test_chat_is_only_visible_to_conversation_participants(self):
        conversation = self.create_chat()
        self.client.force_login(self.other_user)

        response = self.client.get(reverse("chat-conversation", args=[conversation.pk]))

        self.assertEqual(response.status_code, 404)

    def test_chat_inbox_and_accepted_conversation_render(self):
        conversation = self.create_chat()
        self.client.force_login(self.learner)

        inbox_response = self.client.get(reverse("chat-home"))
        chat_response = self.client.get(reverse("chat-conversation", args=[conversation.pk]))

        self.assertEqual(inbox_response.status_code, 200)
        self.assertContains(inbox_response, "Active chats")
        self.assertEqual(chat_response.status_code, 200)
        self.assertContains(chat_response, "Write a message...")

    def test_unread_chat_messages_are_badged_and_marked_read_when_opened(self):
        conversation = self.create_chat()
        chat_message = ChatMessage.objects.create(
            conversation=conversation,
            sender=self.learner,
            text="Unread message",
        )
        self.client.force_login(self.mentor)

        inbox_response = self.client.get(reverse("chat-home"))
        self.assertContains(inbox_response, 'aria-label="1 unread messages"')

        conversation_response = self.client.get(
            reverse("chat-conversation", args=[conversation.pk])
        )

        self.assertEqual(conversation_response.status_code, 200)
        chat_message.refresh_from_db()
        self.assertIsNotNone(chat_message.read_at)

    def test_chat_updates_return_new_messages_and_mark_them_read(self):
        conversation = self.create_chat()
        earlier_message = ChatMessage.objects.create(
            conversation=conversation,
            sender=self.mentor,
            text="Earlier message",
        )
        new_message = ChatMessage.objects.create(
            conversation=conversation,
            sender=self.learner,
            text="New message",
        )
        self.client.force_login(self.mentor)

        response = self.client.get(
            reverse("chat-updates", args=[conversation.pk]),
            {"after": earlier_message.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [message["id"] for message in response.json()["messages"]],
            [new_message.pk],
        )
        self.assertEqual(response.json()["messages"][0]["text"], "New message")
        new_message.refresh_from_db()
        self.assertIsNotNone(new_message.read_at)

    def test_chat_updates_are_restricted_to_accepted_conversation_participants(self):
        conversation = self.create_chat()
        self.client.force_login(self.other_user)

        response = self.client.get(reverse("chat-updates", args=[conversation.pk]))

        self.assertEqual(response.status_code, 404)

    def test_connections_page_shows_accepted_peers_and_incoming_requests(self):
        self.create_chat()
        participant_one, participant_two = sorted((self.learner, self.other_user), key=lambda user: user.pk)
        incoming = ChatConversation.objects.create(
            participant_one=participant_one,
            participant_two=participant_two,
            requested_by=self.other_user,
            status=ChatConversation.PENDING,
        )
        self.client.force_login(self.learner)

        response = self.client.get(reverse("connections"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "@mentor")
        self.assertContains(response, "@other")
        self.assertContains(response, "Accept")
        self.assertEqual(incoming.status, ChatConversation.PENDING)

    def test_connections_search_can_send_a_request_and_return_to_connections(self):
        self.client.force_login(self.learner)

        response = self.client.get(reverse("connections"), {"q": "other"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "@other")
        response = self.client.post(
            reverse("request-chat", args=[self.other_user.pk]),
            {"return_to": "connections"},
        )

        self.assertRedirects(response, reverse("connections"))
        conversation = ChatConversation.objects.get()
        self.assertEqual(conversation.requested_by, self.learner)
        self.assertEqual(conversation.status, ChatConversation.PENDING)

    def test_mentor_page_loads_for_users_without_a_profile_record(self):
        profileless_mentor = User.objects.create_user(username="profileless-mentor")
        SkillOffering.objects.create(user=profileless_mentor, skill=self.skill)
        another_skill = Skill.objects.create(name="Data science", category="Technology")
        SkillOffering.objects.create(user=profileless_mentor, skill=another_skill)

        response = self.client.get(reverse("mentor-detail", args=[profileless_mentor.pk]))

        self.assertEqual(response.status_code, 200)

    def test_signed_in_student_can_request_chat_from_mentor_profile(self):
        self.client.force_login(self.learner)

        response = self.client.get(reverse("mentor-detail", args=[self.mentor.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Request to chat")

    def test_session_booking_requires_a_valid_skill_id(self):
        self.client.force_login(self.learner)

        response = self.client.get(
            reverse("book-session", args=[self.mentor.pk]),
            {"skill": "not-a-number"},
        )

        self.assertEqual(response.status_code, 404)

    def test_chat_inbox_search_can_start_a_request_to_another_student(self):
        self.client.force_login(self.learner)

        response = self.client.get(reverse("chat-home"), {"q": "mentor"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "@mentor")
        self.assertContains(response, "Request")

        response = self.client.post(reverse("request-chat", args=[self.mentor.pk]))

        self.assertRedirects(response, reverse("chat-home"))
        conversation = ChatConversation.objects.get()
        self.assertEqual(conversation.requested_by, self.learner)
        self.assertEqual(conversation.status, ChatConversation.PENDING)


class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="reset-user",
            email="reset@example.com",
            password="old-password-123",
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_otp_and_password_change(self):
        response = self.client.post(
            reverse("password_reset"),
            {"email": "reset@example.com"},
        )

        self.assertRedirects(response, reverse("password-reset-verify"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("verification code", mail.outbox[0].subject.lower())
        code = self.extract_code(mail.outbox[0].body)

        response = self.client.post(
            reverse("password-reset-verify"),
            {"code": code},
        )
        self.assertRedirects(response, reverse("password-reset-change"))

        response = self.client.post(
            reverse("password-reset-change"),
            {
                "new_password1": "new-password-456",
                "new_password2": "new-password-456",
            },
        )

        self.assertRedirects(response, reverse("password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("new-password-456"))
        self.assertNotEqual(
            EmailOTP.objects.get(user=self.user, purpose=EmailOTP.PASSWORD_RESET).consumed_at,
            None,
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_does_not_reveal_unknown_accounts(self):
        response = self.client.post(
            reverse("password_reset"),
            {"email": "unknown@example.com"},
        )

        self.assertRedirects(response, reverse("password-reset-verify"))
        self.assertEqual(len(mail.outbox), 0)

        response = self.client.post(
            reverse("password-reset-verify"),
            {"code": "123456"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "incorrect or has already been used")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_expired_password_reset_otp_is_rejected(self):
        self.client.post(reverse("password_reset"), {"email": "reset@example.com"})
        otp = EmailOTP.objects.get(user=self.user, purpose=EmailOTP.PASSWORD_RESET)
        otp.expires_at = timezone.now() - timedelta(seconds=1)
        otp.save(update_fields=["expires_at"])

        response = self.client.post(
            reverse("password-reset-verify"),
            {"code": self.extract_code(mail.outbox[0].body)},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "code has expired")

    @staticmethod
    def extract_code(message):
        import re

        return re.search(r"(?m)^(\d{6})$", message).group(1)


class EmailOTPRegistrationTests(TestCase):
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_new_account_must_verify_email_before_login(self):
        response = self.client.post(
            reverse("signup"),
            {
                "username": "new-student",
                "first_name": "New",
                "email": "new-student@example.com",
                "password1": "Safe-Skillx-Password-9842!",
                "password2": "Safe-Skillx-Password-9842!",
            },
        )

        self.assertRedirects(response, reverse("verify-email"))
        user = User.objects.get(username="new-student")
        self.assertFalse(user.is_active)
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertEqual(len(mail.outbox), 1)
        code = PasswordResetTests.extract_code(mail.outbox[0].body)

        self.client.post(
            reverse("login"),
            {"username": "new-student", "password": "Safe-Skillx-Password-9842!"},
        )
        user.refresh_from_db()
        self.assertFalse(user.is_active)

        response = self.client.post(reverse("verify-email"), {"code": code})

        self.assertRedirects(response, reverse("profile"))
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertTrue(response.wsgi_request.user.is_authenticated)
        self.assertEqual(SkillCreditTransaction.balance_for(user), 1)
        self.assertEqual(
            SkillCreditTransaction.objects.filter(
                user=user,
                transaction_type=SkillCreditTransaction.WELCOME,
            ).count(),
            1,
        )

        self.client.post(reverse("verify-email"), {"code": code})
        self.assertEqual(SkillCreditTransaction.balance_for(user), 1)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_signup_otp_is_single_use_and_limited_to_five_attempts(self):
        self.client.post(
            reverse("signup"),
            {
                "username": "otp-student",
                "first_name": "OTP",
                "email": "otp-student@example.com",
                "password1": "Safe-Skillx-Password-9842!",
                "password2": "Safe-Skillx-Password-9842!",
            },
        )
        user = User.objects.get(username="otp-student")
        for _ in range(5):
            self.client.post(reverse("verify-email"), {"code": "000000"})

        otp = EmailOTP.objects.get(user=user, purpose=EmailOTP.SIGNUP)
        self.assertEqual(otp.attempts, 5)
        self.assertFalse(user.is_active)
        self.assertEqual(SkillCreditTransaction.balance_for(user), 0)

        response = self.client.post(
            reverse("verify-email"),
            {"code": PasswordResetTests.extract_code(mail.outbox[0].body)},
        )

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_signup_code_resend_obeys_cooldown(self):
        self.client.post(
            reverse("signup"),
            {
                "username": "resend-student",
                "first_name": "Resend",
                "email": "resend-student@example.com",
                "password1": "Safe-Skillx-Password-9842!",
                "password2": "Safe-Skillx-Password-9842!",
            },
        )

        response = self.client.post(reverse("resend-signup-otp"))

        self.assertRedirects(response, reverse("verify-email"))
        self.assertEqual(len(mail.outbox), 1)
