from zoneinfo import ZoneInfo

from django.utils import timezone

from .models import Profile


class UserTimezoneMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        timezone.deactivate()
        if request.user.is_authenticated:
            timezone_name = Profile.objects.filter(
                user_id=request.user.pk,
            ).values_list("timezone", flat=True).first()
            if timezone_name:
                timezone.activate(ZoneInfo(timezone_name))

        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()
