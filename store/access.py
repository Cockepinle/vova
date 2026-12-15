from posixpath import normpath

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.urls import reverse
from django.utils.cache import add_never_cache_headers


SECTION_LABELS = {
    "products": "Товары",
    "categories": "Категории",
    "variants": "Модификации",
    "promotions": "Акции",
    "customers": "Покупатели",
    "orders": "Заказы",
    "requests": "Запросы КП",
    "settings": "Настройки сайта и оформление",
    "pages": "Страницы, баннеры и блоки",
    "media": "Медиатека",
    "employees": "Сотрудники на сайте",
    "fields": "Поля товаров",
    "payment_methods": "Оплата",
    "delivery_methods": "Доставка",
    "users": "Управление пользователями",
}

SECTION_PERMISSIONS = {
    key: f"store.access_management_{key}" for key in SECTION_LABELS
}
SECTION_PERMISSIONS["legal"] = "store.change_pagecontent"

ROUTE_SECTIONS = {
    "products": "products",
    "categories": "categories",
    "variant-groups": "variants",
    "promotions": "promotions",
    "customers": "customers",
    "orders": "orders",
    "requests": "requests",
    "settings": "settings",
    "pages": "pages",
    "media": "media",
    "employees": "employees",
    "fields": "fields",
    "payment-methods": "payment_methods",
    "delivery-methods": "delivery_methods",
    "users": "users",
}

VISIBILITY_SECTIONS = {
    "product": "products",
    "category": "categories",
    "employee": "employees",
    "field": "fields",
    "promotion": "promotions",
    "delivery": "delivery_methods",
    "payment": "payment_methods",
    "page": "pages",
}

RELATED_SECTION_REQUIREMENTS = {
    "management_category_products": "products",
    "management_category_filter_create": "fields",
    "management_category_filter_edit": "fields",
    "management_category_filter_delete": "fields",
    "management_product_prices": "customers",
}


def has_section_access(user, section):
    permission = SECTION_PERMISSIONS.get(section)
    return bool(permission and user.is_active and user.is_staff and user.has_perm(permission))


def can_preview_builder(request):
    if request.GET.get("preview_builder") != "1" or not has_section_access(request.user, "pages"):
        return False
    match = request.resolver_match
    if not match:
        return False
    if match.url_name == "document_page":
        return match.kwargs.get("slug") in {"privacy", "offer"} and has_section_access(request.user, "legal")
    if match.url_name == "custom_page":
        return request.GET.get("preview") == "1"
    return match.url_name in {"storefront", "home", "catalog", "contacts", "promotions"}


def preview_page_blocks(request, page):
    overlay = getattr(request, "block_preview_overlay", None)
    if overlay and overlay[0] == page.pk:
        return overlay[1:]
    return page.working_blocks()


class ManagementAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = "/" + request.path_info.replace("\\", "/").lstrip("/")
        path = normpath(path).casefold()
        protected_paths = {"/media/requests/"}
        if settings.MEDIA_URL.startswith("/"):
            protected_paths.add(settings.MEDIA_URL.casefold().rstrip("/") + "/requests/")
        if path.startswith(tuple(protected_paths)) and not has_section_access(request.user, "requests"):
            return JsonResponse({"error": "Недостаточно прав для доступа к вложению."}, status=403)
        response = self.get_response(request)
        if response.status_code == 200 and can_preview_builder(request):
            response["X-Frame-Options"] = "SAMEORIGIN"
            response["X-Robots-Tag"] = "noindex, nofollow"
            add_never_cache_headers(response)
        return response

    def process_view(self, request, view, args, kwargs):
        match = request.resolver_match
        if match.namespace == "admin":
            # The technical admin exposes model relations and account/group editors.
            if request.user.is_staff and not request.user.is_superuser:
                raise PermissionDenied
            return None

        name = match.url_name
        parts = match.route.strip("/").split("/")
        if parts[:2] == ["api", "management"]:
            section = "orders" if parts[2:3] == ["orders"] else None
        elif parts[0] == "management":
            if name in {"management_login", "management_logout"}:
                return None
            if name == "management_record_visibility":
                section = VISIBILITY_SECTIONS.get(kwargs["kind"])
            elif name in {"management_media_upload", "management_media_replace", "management_media_delete"}:
                section = "media"
            else:
                section = ROUTE_SECTIONS.get(parts[1]) if len(parts) > 1 else None
        else:
            return None

        user = request.user
        if not (user.is_active and user.is_staff):
            if name == "management_media_upload_api":
                return None  # The handler preserves its JSON session error.
            return redirect_to_login(request.get_full_path(), reverse("management_login"))
        if user.is_superuser or name == "management_dashboard":
            return None
        related_section = RELATED_SECTION_REQUIREMENTS.get(name)
        if has_section_access(user, section) and (
            related_section is None or has_section_access(user, related_section)
        ):
            return None
        if name in {"management_media_api", "management_media_upload_api"}:
            return JsonResponse({"error": "Недостаточно прав для доступа к медиатеке."}, status=403)
        raise PermissionDenied
