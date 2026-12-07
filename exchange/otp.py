import secrets
from datetime import timedelta
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import EmailOTP


OTP_LIFETIME = timedelta(minutes=10)
OTP_RESEND_COOLDOWN = timedelta(seconds=60)
OTP_MAX_ATTEMPTS = 5


class OTPEmailError(Exception):
    pass


def _code_digest(user, purpose, code):
    return salted_hmac(
        "exchange.email_otp",
        f"{user.pk}:{purpose}:{code}",
    ).hexdigest()


def issue_email_otp(user, purpose):
    now = timezone.now()
    code = f"{secrets.randbelow(1_000_000):06d}"
    otp, created = EmailOTP.objects.get_or_create(
        user=user,
        purpose=purpose,
        defaults={
            "code_hash": "",
            "created_at": now - OTP_RESEND_COOLDOWN,
            "expires_at": now,
        },
    )
    if not created:
        retry_after = otp.created_at + OTP_RESEND_COOLDOWN - now
        if retry_after.total_seconds() > 0:
            return int(retry_after.total_seconds()) + 1

    otp.code_hash = _code_digest(user, purpose, code)
    otp.created_at = now
    otp.expires_at = now + OTP_LIFETIME
    otp.attempts = 0
    otp.consumed_at = None
    otp.save()

    subject = "Your SkillxChange verification code"
    message = render_to_string(
        "registration/email_otp.txt",
        {
            "user": user,
            "code": code,
            "purpose": purpose,
            "expiry_minutes": int(OTP_LIFETIME.total_seconds() // 60),
        },
    )
    try:
        sent = send_mail(
            subject,
            message,
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )
    except (SMTPException, OSError) as error:
        otp.consumed_at = timezone.now()
        otp.created_at = timezone.now() - OTP_RESEND_COOLDOWN
        otp.save(update_fields=["consumed_at", "created_at"])
        raise OTPEmailError("The verification email could not be sent.") from error

    if sent != 1:
        otp.consumed_at = timezone.now()
        otp.created_at = timezone.now() - OTP_RESEND_COOLDOWN
        otp.save(update_fields=["consumed_at", "created_at"])
        raise OTPEmailError("The verification email could not be sent.")
    return 0


def verify_email_otp(user, purpose, code):
    with transaction.atomic():
        otp = (
            EmailOTP.objects.select_for_update()
            .filter(user=user, purpose=purpose)
            .first()
        )
        if otp is None or otp.consumed_at is not None:
            return "invalid"
        if otp.expires_at <= timezone.now():
            return "expired"
        if otp.attempts >= OTP_MAX_ATTEMPTS:
            return "locked"

        otp.attempts += 1
        if constant_time_compare(otp.code_hash, _code_digest(user, purpose, code)):
            otp.consumed_at = timezone.now()
            otp.save(update_fields=["attempts", "consumed_at"])
            return "valid"

        otp.save(update_fields=["attempts"])
        return "locked" if otp.attempts >= OTP_MAX_ATTEMPTS else "invalid"
