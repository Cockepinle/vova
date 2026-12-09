from datetime import datetime, timezone as datetime_timezone
from ipaddress import IPv6Address, ip_address

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import PublicMailThrottleBucket


WINDOW_SECONDS = 15 * 60


def _request_ip(request):
    address = request.META.get("REMOTE_ADDR", "")
    if settings.IS_VERCEL:
        address = request.headers.get("X-Vercel-Forwarded-For") or address
    elif address in settings.MAIL_TRUSTED_PROXY_IPS:
        address = request.headers.get("X-Real-IP") or address
    try:
        address = ip_address(address)
    except ValueError:
        return "unknown"
    if address.version == 6:
        return str(IPv6Address(int(address) >> 64 << 64)) + "/64"
    return str(address)


@transaction.atomic
def limit_public_mail(request, scope, *, recipient=None):
    """Count attempts across workers, including attempts during an SMTP outage."""
    now = timezone.now()
    window = int(now.timestamp()) // WINDOW_SECONDS
    end = (window + 1) * WINDOW_SECONDS
    expires = datetime.fromtimestamp(end, tz=datetime_timezone.utc)
    counters = [(f"{scope}:ip:{_request_ip(request)}", 12 if recipient else 8)]
    if recipient:
        counters.append((f"{scope}:recipient:{recipient.strip().casefold()}", 4))

    PublicMailThrottleBucket.objects.filter(expires_at__lte=now).delete()
    for identity, maximum in counters:
        key = salted_hmac("public-mail-limit", f"{window}:{identity}", algorithm="sha256").hexdigest()
        bucket, _ = PublicMailThrottleBucket.objects.select_for_update().get_or_create(
            key=key, defaults={"expires_at": expires},
        )
        if bucket.count >= maximum:
            return JsonResponse(
                {"error": "Слишком много запросов. Попробуйте позже."},
                status=429, headers={"Retry-After": str(end - int(now.timestamp()))},
            )
        bucket.count += 1
        bucket.save(update_fields=["count"])
    return None
