from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateformat import format as date_format
from zoneinfo import ZoneInfo

from ...models import Profile, SessionBooking


class Command(BaseCommand):
    help = "Email each participant a reminder for accepted sessions within 24 hours."

    def handle(self, *args, **options):
        now = timezone.now()
        booking_ids = list(
            SessionBooking.objects.filter(
                status=SessionBooking.ACCEPTED,
                reminder_sent_at__isnull=True,
                scheduled_for__gt=now,
                scheduled_for__lte=now + timedelta(hours=24),
            ).values_list("pk", flat=True)
        )
        sent_count = 0

        for booking_id in booking_ids:
            for participant_field, recipient_field in (
                ("learner_reminder_sent_at", "learner"),
                ("mentor_reminder_sent_at", "mentor"),
            ):
                with transaction.atomic():
                    booking = (
                        SessionBooking.objects.select_for_update()
                        .select_related("learner", "mentor", "skill")
                        .filter(pk=booking_id)
                        .first()
                    )
                    if booking is None:
                        continue

                    send_time = timezone.now()
                    if (
                        booking.status != SessionBooking.ACCEPTED
                        or booking.reminder_sent_at is not None
                        or getattr(booking, participant_field) is not None
                        or booking.scheduled_for <= send_time
                        or booking.scheduled_for > send_time + timedelta(hours=24)
                    ):
                        continue

                    recipient = getattr(booking, recipient_field)
                    if not recipient.email:
                        self.stderr.write(
                            self.style.ERROR(
                                f"Skipping reminder for {recipient.username}: no email address."
                            )
                        )
                        continue

                    timezone_name = (
                        Profile.objects.filter(user_id=recipient.pk)
                        .values_list("timezone", flat=True)
                        .first()
                        or settings.TIME_ZONE
                    )
                    recipient_timezone = ZoneInfo(timezone_name)
                    session_time = date_format(
                        booking.scheduled_for.astimezone(recipient_timezone),
                        "l, F j, g:i A",
                    )
                    other_user = booking.mentor if recipient_field == "learner" else booking.learner
                    subject = f"Reminder: your {booking.skill.name} session is within 24 hours"
                    message = (
                        "Your accepted peer-learning session is coming up.\n\n"
                        f"Skill: {booking.skill.name}\n"
                        f"With: {other_user.get_full_name() or other_user.username}\n"
                        f"When: {session_time} ({timezone_name})\n\n"
                        "Open SkillxChange to review your sessions."
                    )
                    sent = send_mail(
                        subject,
                        message,
                        settings.DEFAULT_FROM_EMAIL,
                        [recipient.email],
                        fail_silently=False,
                    )
                    if sent != 1:
                        raise CommandError(
                            f"Email backend did not confirm the reminder for session {booking.pk}."
                        )

                    reminder_sent_at = timezone.now()
                    setattr(booking, participant_field, reminder_sent_at)
                    update_fields = [participant_field]
                    if (
                        booking.learner_reminder_sent_at is not None
                        and booking.mentor_reminder_sent_at is not None
                    ):
                        booking.reminder_sent_at = reminder_sent_at
                        update_fields.append("reminder_sent_at")
                    booking.save(update_fields=update_fields)
                    sent_count += 1

        self.stdout.write(self.style.SUCCESS(f"Sent {sent_count} participant reminder(s)."))
