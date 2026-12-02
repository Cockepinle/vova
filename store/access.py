from posixpath import normpath

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.urls import reverse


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
        return self.get_response(request)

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
