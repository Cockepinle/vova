import logging
import secrets
from datetime import timedelta
from django.core.mail import send_mail
from django.db.models import Q
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from ..models import Category, EmailVerificationCode, FavoriteItem, Product
from .catalog import get_store_products, serialize_product


logger = logging.getLogger(__name__)

def auth_required_payload():
    return JsonResponse({"auth_required": True, "error": "Войдите или зарегистрируйтесь, чтобы продолжить"}, status=403)

def send_account_code(email, subject, text, *, purpose=None):
    code = str(100000 + secrets.randbelow(900000))
    try:
        if send_mail(subject, text.format(code=code), None, [email], fail_silently=False) != 1:
            raise RuntimeError("Email backend did not accept the message")
    except Exception:
        logger.warning("Account verification email could not be sent")
        return None, "Не удалось отправить код на почту. Попробуйте ещё раз позже."

    pending = EmailVerificationCode.objects.filter(email=email, is_used=False)
    if purpose:
        pending = pending.filter(payload__type=purpose)
    pending.update(is_used=True)

    return code, "Мы отправили код подтверждения на email."


def check_account_verification(email, code, purpose):
    """Check the newest code within the caller's transaction."""
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None
    purpose_filter = Q(payload__type=purpose)
    if purpose == "registration":
        purpose_filter |= Q(payload__has_key="password")  # Legacy pending signups.
    verification = EmailVerificationCode.objects.select_for_update().filter(
        purpose_filter, email=email,
        created_at__gte=timezone.now() - timedelta(minutes=15),
    ).order_by("-created_at", "-pk").first()
    if not verification or verification.is_used:
        return None
    if constant_time_compare(verification.code, code):
        return verification
    attempts = verification.payload.get("failed_attempts", 0) + 1
    verification.payload["failed_attempts"] = attempts
    verification.is_used = attempts >= 5
    if verification.is_used:
        verification.payload = {"type": purpose}
    verification.save(update_fields=["payload", "is_used"])
    return None


def consume_account_verification(verification, purpose):
    verification.is_used = True
    verification.payload = {"type": purpose}
    verification.save(update_fields=["is_used", "payload"])

def get_favorite_ids(request):
    if not request.user.is_authenticated:
        return []

    return [str(product_id) for product_id in FavoriteItem.objects.filter(user=request.user, product__status=Product.STATUS_PUBLISHED, product__category_id__in=Category.visible_ids()).values_list("product_id", flat=True)]

def get_favorites_context(request):
    favorite_ids = get_favorite_ids(request)
    favorite_products = [serialize_product(product, request) for product in get_store_products().filter(id__in=favorite_ids)]

    return {
        "favorite_ids": favorite_ids,
        "favorite_products": favorite_products,
        "favorite_count": len(favorite_ids),
        "account_user": request.user if request.user.is_authenticated else None,
    }
