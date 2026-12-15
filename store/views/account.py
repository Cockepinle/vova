from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from ..account_forms import RegistrationDetailsForm
from ..mail_throttle import limit_public_mail
from ..services.site import apply_common_context

from .common import CartItem, CustomerProfile, CustomerRequest, EmailVerificationCode, FavoriteItem, JsonResponse, Order, SiteSettings, User, auth_required_payload, authenticate

from ..services.accounts import check_account_verification, consume_account_verification
from .common import cart_payload, get_favorite_ids, get_object_or_404, get_product, get_store_products, get_store_products_queryset, json, login, logout
from .common import merge_session_cart_to_user, normalize_quantity, notify_manager_safely, require_GET, require_POST, send_account_code, serialize_order, serialize_product, staff_member_required, transaction

@never_cache
@require_GET
@login_required(login_url="account_sign_in")
def account(request):
    context = {
        "show_footer_cta": False,
        "account_orders": Order.objects.filter(user=request.user)
        .select_related("payment_method", "delivery_method")
        .prefetch_related("items")
        .order_by("-created_at"),
    }
    return render(request, "store/account.html", apply_common_context(request, context))


@never_cache
@require_GET
def account_sign_in(request):
    if request.user.is_authenticated:
        return redirect("account")
    return render(request, "store/account.html", apply_common_context(request, {"show_footer_cta": False}))


@require_POST
def create_customer_request(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    if not isinstance(payload, dict) or any(
        not isinstance(payload.get(field, ""), str)
        for field in ("name", "email", "text", "company", "phone", "request_type")
    ):
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    name = payload.get("name", "").strip()
    email = payload.get("email", "").strip().lower()
    text = payload.get("text", "").strip()

    if not name or not email or not text:
        return JsonResponse({"error": "Заполните имя, email и описание заявки"}, status=400)
    if limited := limit_public_mail(request, "request"):
        return limited

    customer_request = CustomerRequest.objects.create(
        user=request.user if request.user.is_authenticated else None,
        name=name,
        company=(payload.get("company") or "").strip(),
        email=email,
        phone=(payload.get("phone") or "").strip(),
        text=text,
        request_type=(payload.get("request_type") or CustomerRequest.TYPE_QUOTE),
    )
    notify_manager_safely(
        "Новый запрос на КП",
        "\n".join(
            [
                f"Дата заявки: {customer_request.created_at:%d.%m.%Y %H:%M}",
                f"Клиент: {customer_request.name}",
                f"Телефон: {customer_request.phone or 'не указан'}",
                f"Email: {customer_request.email}",
                f"Компания: {customer_request.company or 'не указана'}",
                "",
                "Текст запроса:",
                customer_request.text,
            ]
        ),
    )

    return JsonResponse({"ok": True, "message": "Запрос на КП сохранён. Мы свяжемся с вами."})

@require_POST
def account_login(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    email = (payload.get("email") or "").strip().lower()
    password = payload.get("password") or ""
    user = authenticate(request, username=email, password=password)

    if not user or user.is_staff or user.is_superuser:
        return JsonResponse({"error": "Неверный email или пароль"}, status=400)

    login(request, user)
    CustomerProfile.objects.get_or_create(user=user)
    merge_session_cart_to_user(request, user)

    return JsonResponse({"ok": True, "redirect_url": reverse("account"), "user": {"name": user.get_full_name() or user.username, "email": user.email}})

@require_POST
@transaction.atomic
def repeat_order(request, order_id):
    if not request.user.is_authenticated:
        return auth_required_payload()
    if not SiteSettings.get_solo().allow_repeat_orders:
        return JsonResponse({"error": "Повторные заказы отключены настройками магазина."}, status=409)
    order = get_object_or_404(Order.objects.prefetch_related("items"), pk=order_id, user=request.user)
    available = {
        product.pk: product for product in get_store_products_queryset().filter(
            pk__in=[item.product_id for item in order.items.all()]
        )
    }
    skipped = []
    added = 0
    for item in order.items.all():
        product = available.get(item.product_id)
        if not product:
            skipped.append(item.product_name)
            continue
        cart_item, _created = CartItem.objects.select_for_update().get_or_create(
            user=request.user, product=product, defaults={"quantity": 0}
        )
        cart_item.quantity = normalize_quantity(product, cart_item.quantity + item.quantity)
        cart_item.save(update_fields=["quantity", "updated_at"])
        added += 1
    if not added:
        return JsonResponse({"error": "В заказе нет доступных для покупки товаров.", "skipped": skipped}, status=409)
    message = "Товары добавлены в текущую корзину по актуальным ценам."
    if skipped:
        message += " Недоступны: " + ", ".join(skipped) + "."
    return JsonResponse({"ok": True, "message": message, "skipped": skipped, "cart": cart_payload(request)})

@staff_member_required(login_url="management_login")
@require_GET
def api_management_order_detail(request, order_id):
    order = Order.objects.select_related("user", "payment_method").prefetch_related("items").get(pk=order_id)
    return JsonResponse({"order": serialize_order(order, include_items=True)})

@require_GET
def account_order_detail(request, order_id):
    if not request.user.is_authenticated:
        return auth_required_payload()
    order = get_object_or_404(
        Order.objects.select_related("payment_method", "delivery_method").prefetch_related("items", "payments", "status_history"),
        pk=order_id, user=request.user,
    )
    return JsonResponse({"order": serialize_order(order, include_items=True)})

@require_POST
def account_logout(request):
    logout(request)
    return JsonResponse({"ok": True, "redirect_url": reverse("storefront")})

@require_POST
@transaction.atomic
def account_verify(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    email = (payload.get("email") or "").strip().lower()
    code = (payload.get("code") or "").strip()
    verification = check_account_verification(email, code, "registration")

    if not verification:
        return JsonResponse({"error": "Неверный код подтверждения"}, status=400)

    data = verification.payload
    if User.objects.filter(username=email).exists() or User.objects.filter(email=email).exists():
        consume_account_verification(verification, "registration")
        return JsonResponse({"error": "Пользователь с таким email уже существует"}, status=400)

    try:
        with transaction.atomic():
            user = User.objects.create_user(username=email, email=email, password=data.get("password"))
    except IntegrityError:
        consume_account_verification(verification, "registration")
        return JsonResponse({"error": "Пользователь с таким email уже существует"}, status=409)
    if password_hash := data.get("password_hash"):
        user.password = password_hash
        user.save(update_fields=["password"])
    name = data.get("name", "")
    if name:
        parts = name.split(" ", 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ""
        user.save(update_fields=["first_name", "last_name"])

    CustomerProfile.objects.create(user=user, company=data.get("company", ""), phone=data.get("phone", ""))
    consume_account_verification(verification, "registration")
    login(request, user)
    merge_session_cart_to_user(request, user)

    return JsonResponse({"ok": True, "redirect_url": reverse("account"), "user": {"name": user.get_full_name() or user.username, "email": user.email}})

@require_POST
@transaction.atomic
def toggle_favorite(request):
    if not request.user.is_authenticated:
        return auth_required_payload()

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
        product_id = str(payload.get("product_id") or "")
        desired = payload.get("is_favorite")
        if desired is not None and type(desired) is not bool:
            raise ValueError
    except (ValueError, AttributeError):
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    product = get_product(product_id, with_details=False)

    if not product:
        return JsonResponse({"error": "Товар не найден"}, status=404)

    User.objects.select_for_update().get(pk=request.user.pk)
    if desired is None:
        desired = not FavoriteItem.objects.filter(user=request.user, product=product).exists()
    if desired:
        FavoriteItem.objects.get_or_create(user=request.user, product=product)
    else:
        FavoriteItem.objects.filter(user=request.user, product=product).delete()

    favorites = get_favorite_ids(request)

    return JsonResponse(
        {
            "ids": favorites,
            "count": len(favorites),
            "items": [serialize_product(product, request) for product in get_store_products().filter(id__in=favorites)],
            "is_favorite": desired,
            "product_id": str(product.pk),
        }
    )

@require_POST
def account_password_reset_request(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    if not isinstance(payload, dict) or not isinstance(payload.get("email"), str):
        return JsonResponse({"error": "Введите email"}, status=400)
    email = payload["email"].strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        return JsonResponse({"error": "Введите корректный email"}, status=400)
    if limited := limit_public_mail(request, "account-code", recipient=email):
        return limited

    customers = User.objects.filter(is_staff=False, is_superuser=False)
    user = customers.filter(email=email).first() or customers.filter(username=email).first()

    if not user:
        return JsonResponse({"error": "Пользователь с таким email не найден"}, status=404)

    code, message = send_account_code(email, f"Восстановление пароля · {settings.EMAIL_COMPANY_NAME}", "Код для восстановления пароля: {code}")

    if not code:
        return JsonResponse({"error": message}, status=503)

    EmailVerificationCode.objects.create(email=email, code=code, payload={"type": "password_reset"})

    return JsonResponse({"ok": True, "verification_required": True, "message": message})

@require_POST
@transaction.atomic
def account_password_reset_confirm(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    email = (payload.get("email") or "").strip().lower()
    code = (payload.get("code") or "").strip()
    password = payload.get("password") or ""

    if not email or not code or not password:
        return JsonResponse({"error": "Введите email, код и новый пароль"}, status=400)

    verification = check_account_verification(email, code, "password_reset")

    if not verification:
        return JsonResponse({"error": "Неверный код восстановления"}, status=400)

    customers = User.objects.filter(is_staff=False, is_superuser=False).select_for_update()
    user = customers.filter(email=email).first() or customers.filter(username=email).first()

    if not user:
        return JsonResponse({"error": "Пользователь не найден"}, status=404)

    user.set_password(password)
    user.save(update_fields=["password"])
    consume_account_verification(verification, "password_reset")
    login(request, user)
    merge_session_cart_to_user(request, user)

    return JsonResponse({"ok": True, "redirect_url": reverse("account"), "message": "Пароль изменён. Вы вошли в аккаунт."})

@staff_member_required(login_url="management_login")
@require_GET
def api_management_orders(request):
    orders = Order.objects.select_related("user", "payment_method").prefetch_related("items").order_by("-created_at")
    status = request.GET.get("status")

    if status:
        orders = orders.filter(status=status)

    return JsonResponse({"orders": [serialize_order(order) for order in orders[:100]]})

@require_POST
def account_register(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    if not isinstance(payload, dict) or any(
        not isinstance(payload.get(field, ""), str)
        for field in ("name", "email", "company", "phone", "password")
    ):
        return JsonResponse({"error": "Некорректные данные"}, status=400)
    password = payload.get("password", "")
    if not password:
        return JsonResponse({"error": "Пароль обязателен"}, status=400)
    form = RegistrationDetailsForm(payload)
    if not form.is_valid():
        return JsonResponse({"error": form.error_message()}, status=400)
    details = form.cleaned_data
    email = details["email"]

    if limited := limit_public_mail(request, "account-code", recipient=email):
        return limited
    code, message = send_account_code(email, f"Код подтверждения · {settings.EMAIL_COMPANY_NAME}", "Ваш код подтверждения: {code}")

    if not code:
        return JsonResponse({"error": message}, status=503)

    EmailVerificationCode.objects.create(
        email=email,
        code=code,
        payload={
            **details,
            "type": "registration",
            "password_hash": make_password(password),
        },
    )

    return JsonResponse({"ok": True, "verification_required": True, "message": message})

@require_POST
@transaction.atomic
def account_profile(request):
    if not request.user.is_authenticated:
        return auth_required_payload()
    user = User.objects.select_for_update().get(pk=request.user.pk)
    if user.is_staff or user.is_superuser:
        return JsonResponse({"error": "Этот раздел доступен только покупателям."}, status=403)
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        payload = None
    if not isinstance(payload, dict) or any(
        not isinstance(payload.get(field, ""), str)
        for field in ("name", "email", "company", "phone", "code", "legal_address")
    ):
        return JsonResponse({"error": "Некорректные данные"}, status=400)

    form = RegistrationDetailsForm(payload, user=user)
    if not form.is_valid():
        return JsonResponse({"error": form.error_message()}, status=400)
    details = form.cleaned_data
    email = details["email"]
    if "legal_address" in payload:
        legal_address = payload["legal_address"].strip()
        if len(legal_address) > CustomerProfile._meta.get_field("legal_address").max_length:
            return JsonResponse({"error": "Юридический адрес должен содержать не более 500 символов."}, status=400)
        details["legal_address"] = legal_address

    purpose = f"profile_email:{user.pk}"
    verification = None
    if email != user.email:
        if not payload.get("code"):
            if limited := limit_public_mail(request, "account-code", recipient=email):
                return limited
            code, message = send_account_code(
                email, f"Подтверждение нового email · {settings.EMAIL_COMPANY_NAME}",
                "Ваш код подтверждения нового email: {code}", purpose=purpose,
            )
            if not code:
                return JsonResponse({"error": message}, status=503)
            EmailVerificationCode.objects.create(email=email, code=code, payload={"type": purpose})
            return JsonResponse({"verification_required": True, "message": message})

        verification = check_account_verification(email, payload["code"].strip(), purpose)
        if not verification:
            return JsonResponse({"error": "Неверный или просроченный код подтверждения."}, status=400)

    user.first_name, _, user.last_name = details["name"].partition(" ")
    fields = ["first_name", "last_name"]
    if verification:
        user.email = user.username = email
        fields.extend(["email", "username"])
    try:
        with transaction.atomic():
            user.save(update_fields=fields)
    except IntegrityError:
        return JsonResponse({"error": "Пользователь с таким email уже существует."}, status=409)
    profile, _ = CustomerProfile.objects.get_or_create(user=user)
    profile.company = details["company"]
    profile.phone = details["phone"]
    profile_fields = ["company", "phone"]
    if "legal_address" in details:
        profile.legal_address = details["legal_address"]
        profile_fields.append("legal_address")
    profile.save(update_fields=profile_fields)
    if verification:
        consume_account_verification(verification, purpose)

    return JsonResponse({"ok": True, "profile": details, "message": "Данные профиля сохранены."})


@require_GET
def account_orders(request):
    if not request.user.is_authenticated:
        return auth_required_payload()
    orders = Order.objects.filter(user=request.user).select_related("payment_method", "delivery_method").prefetch_related("items", "payments", "status_history").order_by("-created_at")
    return JsonResponse({"orders": [serialize_order(order, include_items=True) for order in orders]})
