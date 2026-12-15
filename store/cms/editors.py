from functools import wraps
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from ..models import AttributeDefinition, Category, DeliveryMethod, Employee, PageContent, PaymentMethod, Product, Promotion
from .common import CHANGE, log_change, management_required


def management_editor(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        request.management_editor = request.GET.get("editor") == "modal"
        if request.management_editor:
            return xframe_options_sameorigin(view)(request, *args, **kwargs)
        return view(request, *args, **kwargs)

    return wrapped


def editor_url(url, **parameters):
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(editor="modal", **parameters)
    return urlunsplit(parts._replace(query=urlencode(query)))


def editor_saved(request, response, *, edit_url=None, record_id=None):
    if not getattr(request, "management_editor", False):
        return response
    parameters = {"editor_saved": "1"}
    if record_id is not None:
        parameters["record"] = record_id
    return redirect(editor_url(edit_url or response.url, **parameters))


@management_required
@require_POST
@transaction.atomic
def record_visibility(request, kind, record_id):
    wants_json = request.headers.get("Accept") == "application/json"
    sections = {
        "product": (Product, "status", "management_products"),
        "category": (Category, "is_active", "management_categories"),
        "employee": (Employee, "status", "management_employees"),
        "field": (AttributeDefinition, "is_visible", "management_fields"),
        "promotion": (Promotion, "is_active", "management_promotions"),
        "delivery": (DeliveryMethod, "is_active", "management_delivery_methods"),
        "payment": (PaymentMethod, "is_active", "management_payment_methods"),
        "page": (PageContent, "is_visible", "management_pages"),
    }
    if kind not in sections:
        raise Http404
    target = request.POST.get("workspace_visibility")
    if target not in {"show", "hide"}:
        if wants_json:
            return JsonResponse({"error": "Укажите, опубликовать или скрыть запись."}, status=400)
        return HttpResponseBadRequest()
    model, field, route = sections[kind]
    records = model.objects.select_for_update().filter(pk=record_id)
    if kind == "page":
        records = records.exclude(page=PageContent.PAGE_TEAM, is_custom=False)
    record = records.first()
    if record is None:
        if wants_json:
            return JsonResponse({"error": "Запись больше недоступна."}, status=404)
        raise Http404
    legal_document = False
    if kind == "page":
        from .legal import LEGAL_KEYS, LEGAL_PERMISSION
        legal_document = not record.is_custom and record.page in LEGAL_KEYS
        if legal_document and not request.user.has_perm(LEGAL_PERMISSION):
            if wants_json:
                return JsonResponse({"error": "Нет прав на изменение юридического документа."}, status=403)
            return HttpResponseForbidden()
    value = target == "show"
    if kind == "employee":
        value = Employee.STATUS_PUBLISHED if value else Employee.STATUS_HIDDEN
    if kind == "product":
        from .products import change_product_status
        value = Product.STATUS_PUBLISHED if value else Product.STATUS_DRAFT
        change_product_status(request, record, value)
    elif getattr(record, field) != value:
        setattr(record, field, value)
        fields = [field]
        if kind in {"employee", "page"}:
            fields.append("updated_at")
        record.save(update_fields=fields)
        log_change(request, record, CHANGE, "Видимость изменена через CMS")
    if wants_json:
        status = value if field == "status" else ("published" if value else "hidden")
        return JsonResponse({"status": status})
    messages.success(request, "Видимость обновлена.")
    if legal_document:
        return redirect(reverse(route) + "?section=legal")
    return redirect(route)
