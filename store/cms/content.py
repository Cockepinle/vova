import copy
import json
import logging
import re
from collections import Counter

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.db.models import Count
from django.template.loader import render_to_string
from django.utils.encoding import filepath_to_uri

from ..access import has_section_access
from ..models import Category, Employee, Product, ProductAttribute, ProductImage
from ..services.content_blocks import (
    BLOCK_FIELD_LABELS, BLOCK_FONTS, BLOCK_GROUPS, BLOCK_LABELS,
    applicable_block_styles, filter_block_css,
    safe_block_styles, sanitize_builder_structure, stored_block_styles,
)
from ..services.home_content import HOME_SECTIONS, home_sections, save_home_section
from ..uploads import MediaProviderError, MediaStorageUnavailable, available_image_file_url, local_media_missing
from .editors import editor_saved, management_editor
from .common import ADDITION, AttributeDefinition, AttributeDefinitionForm, BuilderRevision, CHANGE, DELETION, PageContent, PageContentForm, SiteLinkFormSet, SiteMedia
from .common import SiteMediaForm, SiteSettings, SiteSettingsForm, delete_unreferenced_file, get_object_or_404, log_change, management_required, messages, redirect, render
from .common import require_POST, transaction
from django.http import HttpResponseBadRequest, JsonResponse, QueryDict
from django.urls import resolve, reverse
from django.views.decorators.cache import never_cache
from django.views.csrf import csrf_failure
from django.views.decorators.http import require_http_methods

logger = logging.getLogger(__name__)


MEDIA_REFERENCE_FIELDS = (
    (SiteSettings, ("logo_image",)), (PageContent, ("hero_image",)),
    (Category, ("image", "image_url")), (Product, ("image", "image_url")),
    (ProductImage, ("image", "image_url")),
    (Employee, ("image", "image_url")),
    (ProductAttribute, ("value_file", "value_url")),
)


def media_reference_urls(file):
    url = file.url
    storage = file.storage
    if getattr(storage, "is_local_name", lambda name: True)(file.name):
        return (url, f"/media/{filepath_to_uri(file.name)}")
    return (url,)


def media_usage(media):
    usage = []
    for relation in media._meta.related_objects:
        related = getattr(media, relation.get_accessor_name()).all()
        if relation.related_model is ProductImage:
            usage.extend(f"{image.product.name}: фотография товара" for image in related.select_related("product"))
        else:
            usage.extend(f"{obj}: {relation.field.verbose_name}" for obj in related)
    if not media.file:
        return usage
    media_urls = media_reference_urls(media.file)
    for model, fields in MEDIA_REFERENCE_FIELDS:
        for field in fields:
            lookup = {f"{field}__in": media_urls} if field.endswith("_url") else {field: media.file.name}
            for obj in model.objects.filter(**lookup):
                usage.append(f"{obj}: {model._meta.get_field(field).verbose_name}")

    def structure_uses_media(nodes):
        if not isinstance(nodes, list):
            return False
        for node in nodes:
            if not isinstance(node, dict):
                continue
            content = node.get("content", {})
            if isinstance(content, dict) and (
                str(content.get("media_id", "")) == str(media.pk)
                or content.get("url") in media_urls or content.get("src") in media_urls
            ):
                return True
            if structure_uses_media(node.get("children")):
                return True
        return False

    for page in PageContent.objects.only("pk", "title", "page", "draft_structure", "published_structure"):
        if structure_uses_media(page.draft_structure) or structure_uses_media(page.published_structure):
            usage.append(f"{page}: Изображение блока страницы")
    return usage


def _replace_builder_media_urls(structure, media, old_urls, new_url):
    changed = False
    if not isinstance(structure, list):
        return changed
    for node in structure:
        if not isinstance(node, dict):
            continue
        content = node.get("content")
        if isinstance(content, dict) and (
            str(content.get("media_id", "")) == str(media.pk)
            or content.get("url") in old_urls or content.get("src") in old_urls
        ):
            key = "src" if node.get("type") == "banner" and "src" in content else "url"
            content[key] = new_url
            content["media_id"] = media.pk
            content["alt"] = media.alt
            changed = True
        if _replace_builder_media_urls(node.get("children"), media, old_urls, new_url):
            changed = True
    return changed


def update_builder_media_references(media, old_url, *, old_urls=None):
    old_urls = tuple(old_urls or [old_url])
    new_url = media.file.url
    for page in PageContent.objects.only("pk", "draft_structure", "published_structure"):
        changed_fields = []
        for field in ("draft_structure", "published_structure"):
            structure = getattr(page, field)
            if _replace_builder_media_urls(structure, media, old_urls, new_url):
                setattr(page, field, structure)
                changed_fields.append(field)
        if changed_fields:
            page.save(update_fields=[*changed_fields, "updated_at"])

@management_required
@require_POST
def page_content_delete(request, page_id):
    page = get_object_or_404(PageContent, pk=page_id)
    if not page.is_custom:
        messages.error(request, "Системные страницы нельзя удалить. Можно изменить их содержимое и видимость.")
        return redirect("management_pages")
    if page.children.exists():
        messages.error(request, "Сначала переместите или удалите вложенные страницы.")
        return redirect("management_pages")
    log_change(request, page, DELETION, "Текст страницы удалён")
    page.delete()
    messages.success(request, "Страница удалена.")
    return redirect("management_pages")


def management_csrf_failure(request, reason=""):
    match = request.resolver_match
    if match and match.url_name == "management_record_visibility" and request.headers.get("Accept") == "application/json":
        logger.warning("Publication CSRF check failed: %s", reason)
        return JsonResponse({"error": "Проверка безопасности не пройдена. Обновите страницу и повторите действие."}, status=403)
    if request.path == reverse("management_media_upload_api"):
        logger.warning("Media upload CSRF check failed: %s", reason)
        response = media_access_error(request)
        if response is not None:
            return response
        return JsonResponse({"error": "Не удалось подтвердить сессию. Обновите страницу и повторите загрузку."}, status=403)
    return csrf_failure(request, reason=reason)


def media_access_error(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Срок действия сессии истёк. Войдите в систему повторно"}, status=401)
    if not has_section_access(request.user, "media"):
        return JsonResponse({"error": "Недостаточно прав для загрузки файла"}, status=403)
    return None


@management_required
@require_POST
def site_media_upload(request):
    form = SiteMediaForm(request.POST, request.FILES)
    if not form.is_valid():
        return media_library(request, form=form)
    try:
        with transaction.atomic():
            media = form.save()
    except MediaStorageUnavailable:
        logger.exception("Persistent media storage is not configured")
        form.add_error("file", "На сервере не настроено постоянное хранилище файлов.")
        return media_library(request, form=form)
    except MediaProviderError as error:
        logger.warning("Cloudinary media upload failed: %s", type(error.__cause__).__name__)
        form.add_error("file", error.public_message)
        return media_library(request, form=form)
    except IntegrityError:
        logger.exception("Database rejected the media library record")
        form.add_error("file", "Файл принят, но запись медиатеки не удалось сохранить в базе данных.")
        return media_library(request, form=form)
    except (OSError, ValueError):
        logger.exception("Could not store media uploaded from library")
        form.add_error("file", "Не удалось сохранить файл на сервере")
        return media_library(request, form=form)
    log_change(request, media, ADDITION, "Медиафайл загружен")
    messages.success(request, "Файл загружен в медиатеку.")
    return redirect("management_media")

@management_required
def media_library_api(request):
    kind = request.GET.get("kind") or "image"
    if kind not in {"image", "attachment", "all"}:
        return JsonResponse({"error": "Неизвестный тип файлов."}, status=400)
    items = []
    files = SiteMedia.objects.order_by("-created_at", "-pk")
    if kind == "image":
        files = files.filter(media_type=SiteMedia.TYPE_IMAGE)
    for media in files:
        if kind == "image" and not media.is_image:
            continue
        if kind == "attachment" and media.is_image:
            continue
        try:
            if not media.file:
                continue
            if local_media_missing(media.file):
                continue
            items.append({
                "id": media.pk,
                "title": media.title,
                "filename": media.filename,
                "alt": media.alt,
                "url": media.file.url,
                "type": media.media_type,
            })
        except (OSError, ValueError):
            continue
    return JsonResponse({"items": items})

@require_POST
def media_library_upload_api(request):
    forbidden = media_access_error(request)
    if forbidden is not None:
        return forbidden
    kind = request.POST.get("kind") or "all"
    if request.POST.get("images_only") == "1":
        kind = "image"
    if kind not in {"image", "attachment", "all"}:
        return JsonResponse({"error": "Неизвестный тип файлов."}, status=400)
    form = SiteMediaForm(request.POST, request.FILES, upload_kind=kind)
    if not form.is_valid():
        error = "; ".join(str(error) for errors in form.errors.values() for error in errors)
        return JsonResponse({"error": error or "Проверьте данные файла."}, status=400)
    media = form.save(commit=False)
    try:
        with transaction.atomic():
            media.save()
    except MediaStorageUnavailable:
        logger.exception("Persistent media storage is not configured")
        return JsonResponse({"error": "На сервере не настроено постоянное хранилище файлов."}, status=503)
    except MediaProviderError as error:
        logger.warning("Cloudinary picker upload failed: %s", type(error.__cause__).__name__)
        return JsonResponse({"error": error.public_message}, status=503)
    except IntegrityError:
        logger.exception("Database rejected the media library record")
        return JsonResponse({"error": "Файл принят, но запись медиатеки не удалось сохранить в базе данных."}, status=503)
    except (OSError, ValueError):
        logger.exception("Could not store media uploaded from picker")
        return JsonResponse({"error": "Не удалось сохранить файл на сервере"}, status=503)
    log_change(request, media, ADDITION, "Медиафайл загружен через выборщик")
    result = {
        "id": media.pk,
        "title": media.title,
        "filename": media.filename,
        "alt": media.alt,
        "url": media.file.url,
        "type": media.media_type,
    }
    if request.POST.get("library") == "1":
        result["html"] = render_to_string(
            "store/management/media_library_item.html",
            {"row": media_library_row(media, usage=[])}, request=request,
        )
    return JsonResponse(result)

@management_required
def field_list(request):
    fields = AttributeDefinition.objects.annotate(value_count=Count("product_values")).order_by("sort_order", "name")

    return render(
        request,
        "store/management/field_list.html",
        {
            "section": "fields",
            "fields": fields,
        },
    )

@management_required
@require_POST
def site_media_delete(request, media_id):
    try:
        with transaction.atomic():
            media = get_object_or_404(SiteMedia.objects.select_for_update(), pk=media_id)
            usage = media_usage(media)
            if usage:
                messages.error(request, "Файл используется. Сначала уберите его из перечисленных мест: " + "; ".join(usage))
                return redirect("management_media")
            file_field = media.file
            log_change(request, media, DELETION, "Неиспользуемый медиафайл удалён")
            media.delete()
            if file_field:
                transaction.on_commit(lambda: delete_unreferenced_file(file_field.name, file_field.storage), robust=True)
    except IntegrityError:
        messages.error(request, "Файл используется и не может быть удалён.")
    else:
        messages.success(request, "Файл удалён из медиатеки.")
    return redirect("management_media")

@management_required
@require_POST
@transaction.atomic
def field_delete(request, field_id):
    field = get_object_or_404(AttributeDefinition.objects.select_for_update(), pk=field_id)
    ProductAttribute.objects.filter(attribute=field).delete()
    log_change(request, field, DELETION, "Поле удалено через CMS")
    field.delete()
    messages.success(request, "Поле и его значения удалены. Карточки товаров сохранены.")
    return redirect("management_fields")

@management_required
def site_settings(request):
    settings = SiteSettings.get_solo()
    retired_ids = [link.pk for link in settings.links.all() if link.targets_retired_team(link.url)]
    editable_links = settings.links.exclude(pk__in=retired_ids)

    if request.method == "POST":
        form = SiteSettingsForm(request.POST, request.FILES, instance=settings)
        link_formset = SiteLinkFormSet(request.POST, instance=settings, prefix="links", queryset=editable_links)
        old_logo_name = settings.logo_image.name
        old_logo_storage = settings.logo_image.storage
        if form.is_valid() and link_formset.is_valid():
            try:
                with transaction.atomic():
                    settings = form.save()
                    link_formset.save()
                    if old_logo_name and old_logo_name != settings.logo_image.name:
                        transaction.on_commit(
                            lambda: delete_unreferenced_file(old_logo_name, old_logo_storage, settings.pk),
                            robust=True,
                        )
            except OSError:
                form.add_error("logo_image", "Не удалось записать логотип. Повторите загрузку позже.")
            else:
                log_change(request, settings, CHANGE, "Настройки сайта обновлены")
                messages.success(request, "Настройки сайта сохранены.")
                return redirect(request.path + ("?tab=brand" if request.GET.get("tab") == "brand" else ""))
        messages.error(request, "Проверьте ошибки в форме.")
    else:
        form = SiteSettingsForm(instance=settings)
        link_formset = SiteLinkFormSet(instance=settings, prefix="links", queryset=editable_links)

    return render(
        request,
        "store/management/site_settings.html",
        {
            "section": "settings",
            "content_section": "brand" if request.GET.get("tab") == "brand" else "settings",
            "form": form,
            "link_formset": link_formset,
            "media_form": SiteMediaForm(),
        },
    )

@management_required
@management_editor
@require_http_methods(["GET", "POST"])
@transaction.atomic
def site_media_replace(request, media_id):
    records = SiteMedia.objects.select_for_update() if request.method == "POST" else SiteMedia.objects.all()
    media = get_object_or_404(records, pk=media_id)
    if request.method == "GET":
        return render_media_editor(request, media, SiteMediaForm(instance=media))
    old_name = media.file.name
    old_url = media.file.url if old_name else ""
    old_urls = media_reference_urls(media.file) if old_name else set()
    storage = media.file.storage
    upload = request.FILES.get("file")
    form = SiteMediaForm(request.POST, request.FILES, instance=media, auto_id=f"replace_{media_id}_%s")
    if upload and media.is_image and not SiteMedia(file=upload).is_image and media_usage(media):
        form.add_error("file", "Изображение используется на сайте. Для замены выберите другое изображение.")
    if form.is_valid():
        try:
            with transaction.atomic():
                media = form.save()
                if old_name and old_name != media.file.name:
                    for model, fields in MEDIA_REFERENCE_FIELDS:
                        for field in fields:
                            if field.endswith("_url"):
                                model.objects.filter(**{f"{field}__in": old_urls}).update(**{field: media.file.url})
                            else:
                                model.objects.filter(**{field: old_name}).update(**{field: media.file.name})
                    transaction.on_commit(lambda: delete_unreferenced_file(old_name, storage), robust=True)
                if old_url and media.file:
                    update_builder_media_references(media, old_url, old_urls=old_urls)
                log_change(request, media, CHANGE, "Медиафайл и его описание обновлены")
        except OSError:
            form.add_error("file", "Не удалось записать файл. Повторите загрузку позже.")
        else:
            messages.success(request, "Файл обновлён во всех местах использования.")
            return editor_saved(request, redirect("management_media"), edit_url=request.path)
    if request.management_editor:
        return render_media_editor(request, media, form)
    return media_library(request, replacement_form=form)


def render_media_editor(request, media, form):
    return render(request, "store/management/media_edit.html", {
        "section": "media", "item": media, "form": form,
    })

def media_library_row(media, *, form=None, usage=None):
    missing = not media.file or local_media_missing(media.file)
    return {
        "item": media, "url": media.file.url if not missing else "", "missing": missing,
        "usage": media_usage(media) if usage is None else usage,
        "form": form if form is not None else SiteMediaForm(instance=media, auto_id=f"replace_{media.pk}_%s"),
    }


@management_required
def media_library(request, form=None, replacement_form=None):
    rows = [
        media_library_row(media, form=replacement_form if replacement_form is not None and
                          replacement_form.instance.pk == media.pk else None)
        for media in SiteMedia.objects.all()
    ]
    return render(request, "store/management/media_library.html", {"section": "media", "media": rows, "media_form": form or SiteMediaForm()})

@management_required
@management_editor
def page_content_form(request, page_id=None):
    pages = PageContent.objects.exclude(page=PageContent.PAGE_TEAM, is_custom=False)
    page = get_object_or_404(pages, pk=page_id) if page_id else None
    from .legal import LEGAL_KEYS, LEGAL_PERMISSION, edit_document

    if page and not page.is_custom and page.page in LEGAL_KEYS:
        return edit_document(request, page)
    tabs = {
        "texts": ("Тексты страниц", ("title", "h1", "content_title", "content_subtitle", "content_text", "b2b_title")),
        "banners": ("Баннеры", ("hero_label", "subtitle", "hero_button_text", "hero_button_url")),
        "images": ("Изображения страниц", ("hero_media", "mobile_hero_media", "hero_image_alt")),
        "properties": ("Свойства и доступ", ("page_type", "page", "slug", "parent", "sort_order", "is_visible", "requires_login")),
        "seo": ("SEO", ("seo_title", "meta_description", "canonical", "og_title", "og_description", "og_media", "noindex")),
    }
    if page and not page.is_custom and page.page == PageContent.PAGE_HOME:
        tabs["banners"] = ("Баннеры", ("hero_label", "subtitle", "hero_button_text"))
    tab = request.GET.get("tab") or ("texts" if page else "properties")
    if tab not in tabs:
        tab = "texts"

    if request.method == "POST":
        form = PageContentForm(request.POST, request.FILES, instance=page)
        if form.is_valid():
            if form.cleaned_data["page"] in LEGAL_KEYS and not request.user.has_perm(LEGAL_PERMISSION):
                raise PermissionDenied
            is_new = page is None
            try:
                page = form.save()
            except OSError:
                form.add_error("hero_image", "Не удалось записать изображение. Повторите загрузку позже.")
            else:
                log_change(request, page, ADDITION if is_new else CHANGE, "Страница сохранена через CMS")
                messages.success(request, "Страница сохранена.")
                return editor_saved(request, redirect(f"{request.path}?tab={tab}" if not is_new else reverse("management_page_edit", args=[page.pk])))
        if form.errors:
            messages.error(request, "Проверьте ошибки в форме.")
    else:
        form = PageContentForm(instance=page)

    return render(request, "store/management/page_content_form.html", {
        "section": "pages", "content_section": tab if tab in {"texts", "images", "banners"} else "texts",
        "page_content": page, "form": form, "active_tab": tab,
        "tabs": [(key, label, [form[name] for name in fields]) for key, (label, fields) in tabs.items()],
        "preview_url": _page_preview_url(page) if page else "",
    })


@management_required
def page_content_list(request):
    from .legal import LEGAL_KEYS

    if request.GET.get("section") == "legal":
        from .legal import list_documents

        return list_documents(request)
    pages = list(PageContent.objects.exclude(page=PageContent.PAGE_TEAM, is_custom=False)
                 .select_related("parent").order_by("sort_order", "page"))
    page_ids = {page.pk for page in pages}
    children = {}
    for page in pages:
        page.tree_url = (
            f"/pages/{page.slug}/"
            if page.is_custom and page.slug
            else {
                "home": reverse("home"),
                "catalog": "/catalog/",
                "contacts": "/contacts/",
                "promotions": "/promotions/",
                "privacy": "/documents/privacy/",
                "offer": "/documents/offer/",
            }.get(page.page, "")
        )
        page.display_name = page.title or page.get_page_display()
        page.is_protected = not page.is_custom
        page.can_publish = page.is_custom or page.page not in LEGAL_KEYS
        parent_id = page.parent_id if page.parent_id in page_ids else None
        children.setdefault(parent_id, []).append(page)

    def build_tree(parent_id=None, ancestors=frozenset()):
        nodes = []
        for page in children.get(parent_id, []):
            if page.pk in ancestors:
                continue
            page.tree_children = build_tree(parent_id=page.pk, ancestors=ancestors | {page.pk})
            nodes.append(page)
        return nodes

    query = request.GET.get("q", "").strip()
    tree = build_tree()
    sections = {"texts": "Тексты страниц", "banners": "Баннеры", "images": "Изображения страниц",
                "blocks": "Информационные блоки"}
    content_section = request.GET.get("section", "texts")
    if content_section not in sections:
        content_section = "texts"

    return render(
        request,
        "store/management/page_content_list.html",
        {
            "section": "pages",
            "content_section": content_section,
            "content_title": sections[content_section],
        "page_tree": tree,
            "page_count": len(pages),
            "query": query,
        },
    )

@management_required
@require_POST
def page_content_reorder(request):
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return HttpResponseBadRequest("Некорректный JSON.")
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return HttpResponseBadRequest("Ожидался список страниц.")

    try:
        items = [
            (
                int(item["id"]),
                int(item["parent_id"]) if item.get("parent_id") is not None else None,
                int(item.get("order", order)),
            )
            for order, item in enumerate(payload["items"])
        ]
    except (KeyError, TypeError, ValueError):
        return HttpResponseBadRequest("Некорректные данные порядка страниц.")

    page_ids = {page_id for page_id, _, _ in items}
    existing_ids = set(PageContent.objects.exclude(page=PageContent.PAGE_TEAM, is_custom=False).values_list("pk", flat=True))
    if len(page_ids) != len(items) or page_ids != existing_ids:
        return HttpResponseBadRequest("Обновите список страниц и повторите изменение.")

    parent_by_id = {page_id: parent_id for page_id, parent_id, _ in items}
    if any(parent_id is not None and parent_id not in page_ids for parent_id in parent_by_id.values()):
        return HttpResponseBadRequest("Родительская страница не найдена.")
    for page_id, parent_id, order in items:
        if order < 0:
            return HttpResponseBadRequest("Порядок страницы не может быть отрицательным.")
    for page_id in page_ids:
        visited = set()
        current_id = page_id
        while current_id is not None:
            if current_id in visited:
                return HttpResponseBadRequest("Циклическая вложенность страниц запрещена.")
            visited.add(current_id)
            current_id = parent_by_id.get(current_id)

    with transaction.atomic():
        for page_id, parent_id, order in items:
            PageContent.objects.filter(pk=page_id).update(parent_id=parent_id, sort_order=order)
        if items:
            page = PageContent.objects.get(pk=items[0][0])
            log_change(request, page, CHANGE, "Порядок и вложенность страниц обновлены")
    return JsonResponse({"saved": True})


def _block_rows(nodes, prefix="", depth=0):
    if not isinstance(nodes, list):
        return
    for index, node in enumerate(nodes):
        if not isinstance(node, dict):
            continue
        path = f"{prefix}.{index}" if prefix else str(index)
        kind = node.get("type")
        kind = kind if isinstance(kind, str) else ""
        content = node.get("content") or {}
        teaser = (content.get("text") or content.get("alt") or "") if isinstance(content, dict) else ""
        yield {
            "path": path, "depth": depth, "node": node,
            "label": BLOCK_LABELS.get(kind, kind or "Блок"), "teaser": teaser,
        }
        yield from _block_rows(node.get("children"), path, depth + 1)


EDITABLE_TEXT_FIELDS = {
    "heading": ("text",), "text": ("text",), "image": ("alt",), "banner": ("text", "alt"),
    "video": ("text",), "home-heading": ("text",), "home-note": ("text", "description"),
    "home-banner": ("text", "description"), "container": ("text",), "columns": ("text",),
    "section": ("text",),
}
IMAGE_FIELDS = {"image": "url", "banner": "src"}
EDITOR_FIELDS = {"csrfmiddlewaretoken", "version", "action", "block"}


def _editor_styles(kind):
    if kind not in {"heading", "text", "image", "banner", "video", "divider"} | BLOCK_GROUPS:
        return {}
    allowed = {"background-color", "border-radius"}
    if kind in {"heading", "text", "video"}:
        allowed.update({"color", "font-size", "font-family", "font-weight", "text-align"})
    return {key: label for key, label in applicable_block_styles(kind).items() if key in allowed}


def _editor_style_value(kind, key, value):
    if not isinstance(value, str) or key not in _editor_styles(kind) or key not in safe_block_styles({key: value}, kind):
        return False
    if key in {"font-size", "border-radius"}:
        if value == "0":
            return key == "border-radius"
        match = re.fullmatch(r"(\d*\.?\d+)(px|rem)", value)
        if not match:
            return False
        size = float(match[1]) * (16 if match[2] == "rem" else 1)
        return 12 <= size <= 64 if key == "font-size" else size <= 32
    return True


def _set_block_styles(node, changes):
    if not changes:
        return
    styles = stored_block_styles(node)
    for key, value in changes.items():
        if value:
            styles[key] = value
        else:
            styles.pop(key, None)
    node["styles"] = styles
    stored_css = node.get("style_css")
    if isinstance(stored_css, str):
        untouched = [part for part in stored_css.split(";")
                     if part and part.partition(":")[0].strip().lower() not in changes]
        node["style_css"] = ";".join([*untouched, *(f"{key}:{value}" for key, value in changes.items() if value)])
    else:
        node["style_css"] = ";".join(f"{key}:{value}" for key, value in filter_block_css(styles).items())


def _block_update(node, data):
    kind = node.get("type")
    text_fields = EDITABLE_TEXT_FIELDS.get(kind, ())
    styles = _editor_styles(kind)
    image_key = IMAGE_FIELDS.get(kind)
    allowed = EDITOR_FIELDS | {f"content-{key}" for key in text_fields}
    allowed |= {f"{prefix}-{key}" for prefix in ("style", "reset") for key in styles}
    if image_key:
        allowed.add("replace-image")
    if (not text_fields and not styles and not image_key) or set(data) - allowed:
        raise ValueError("Можно менять только доступное содержимое и оформление существующего блока.")
    content = node.get("content")
    content = dict(content) if isinstance(content, dict) else {}
    new_content = {**content, **{
        key: data[f"content-{key}"].strip()[:10000] for key in text_fields if f"content-{key}" in data
    }}
    if image_key and (media_id := data.get("replace-image")):
        media = SiteMedia.objects.filter(pk=media_id, media_type=SiteMedia.TYPE_IMAGE).first() if media_id.isdecimal() and len(media_id) < 19 else None
        image_url = available_image_file_url(media.file) if media else ""
        if not image_url or not _revision_image_url(kind, image_key, image_url):
            raise ValueError("Выберите доступное изображение из медиатеки.")
        new_content.update({image_key: image_url, "media_id": media.pk})
    if new_content != content:
        node["content"] = new_content

    current_styles = stored_block_styles(node)
    changes = {}
    for key, label in styles.items():
        value = data.get(f"style-{key}", "").strip()
        if data.get(f"reset-{key}") == "1":
            if key in current_styles:
                changes[key] = ""
        elif value and value != current_styles.get(key):
            if not _editor_style_value(kind, key, value):
                raise ValueError(f"Проверьте параметр оформления «{label}».")
            changes[key] = value
    _set_block_styles(node, changes)


def _revision_image_url(kind, key, value):
    block = sanitize_builder_structure([{"type": kind, "content": {key: value}}])[0]
    return block["content"].get(key)


def _copy_editable_block(target, source):
    kind = target.get("type")
    if not isinstance(kind, str):
        return
    incoming = source.get("content")
    current = target.get("content")
    if isinstance(incoming, dict):
        content = dict(current) if isinstance(current, dict) else {}
        for key in EDITABLE_TEXT_FIELDS.get(kind, ()):
            if isinstance(incoming.get(key), str):
                content[key] = incoming[key][:10000]
            elif key in content and key not in incoming:
                content.pop(key)
        image_key = IMAGE_FIELDS.get(kind)
        if image_key and isinstance(incoming.get(image_key), str):
            image = _revision_image_url(kind, image_key, incoming[image_key])
            if image:
                content[image_key] = image
                if type(incoming.get("media_id")) is int:
                    content["media_id"] = incoming["media_id"]
                else:
                    content.pop("media_id", None)
        if content != current and (content or isinstance(current, dict)):
            target["content"] = content
    incoming_styles = stored_block_styles(source)
    current_styles = stored_block_styles(target)
    changes = {}
    for key in _editor_styles(kind):
        value = incoming_styles.get(key, "")
        if value != current_styles.get(key, "") and (not value or _editor_style_value(kind, key, value)):
            changes[key] = value
    _set_block_styles(target, changes)


def _apply_block_revision(target, source, *, only=None):
    target_rows, source_rows = list(_block_rows(target)), list(_block_rows(source))

    def identity(row):
        block_id = row["node"].get("id")
        kind = row["node"].get("type")
        return block_id if isinstance(block_id, str) else "", kind if isinstance(kind, str) else ""

    target_counts = Counter(map(identity, target_rows))
    source_counts = Counter(map(identity, source_rows))
    indexed = {identity(row): row for row in source_rows}
    same_tree = [(row["path"], identity(row)) for row in target_rows] == [
        (row["path"], identity(row)) for row in source_rows
    ]
    anonymous = {row["path"]: row for row in source_rows} if same_tree else {}
    matched = False
    for row in target_rows:
        key = identity(row)
        if key[0] and target_counts[key] == source_counts[key] == 1:
            previous = indexed[key]
        elif not key[0]:
            previous = anonymous.get(row["path"])
        else:
            previous = None
        if previous and (only is None or previous["path"] == only):
            _copy_editable_block(row["node"], previous["node"])
            matched = True
    return matched


def _apply_home_revision(target, source):
    current_sections = home_sections(target)
    saved = source.get("home_sections") if isinstance(source, dict) else None
    if not isinstance(saved, dict):
        return target
    for key, incoming in home_sections(source).items():
        if key not in saved:
            continue
        current = current_sections[key]
        updated = copy.deepcopy(current)
        _copy_editable_block(updated, incoming)
        if updated != current:
            target = save_home_section(target, key, updated)
    return target


def _history_design(design, *, home):
    if home:
        return {**(design if isinstance(design, dict) else {}), "home_sections": home_sections(design)}
    return design


def _restored_draft(page, revision):
    structure, design = page.working_blocks()
    _apply_block_revision(structure, revision.structure)
    if not page.is_custom and page.page == PageContent.PAGE_HOME:
        design = _apply_home_revision(design, revision.design)
    return structure, design


def _publishable_blocks(page, structure, design):
    published = copy.deepcopy(page.published_structure)
    _apply_block_revision(published, structure)
    public_design = page.published_design
    if not page.is_custom and page.page == PageContent.PAGE_HOME:
        public_design = _apply_home_revision(public_design, design)
    return published, public_design


def _page_preview_url(page):
    if page.is_custom and page.slug:
        return reverse("custom_page", args=[page.slug]) + "?preview=1"
    return {"home": reverse("home"), "catalog": "/catalog/", "contacts": "/contacts/",
            "promotions": "/promotions/", "privacy": "/documents/privacy/",
            "offer": "/documents/offer/"}.get(page.page, "")


def builder_page(request, pages, page_id):
    from .legal import LEGAL_KEYS

    page = get_object_or_404(pages, pk=page_id)
    if not _page_preview_url(page):
        raise PermissionDenied
    if not page.is_custom and page.page in LEGAL_KEYS and not has_section_access(request.user, "legal"):
        raise PermissionDenied
    return page


def _edited_system_block(design, key, data):
    node = home_sections(design)[key]
    _block_update(node, data)
    return home_sections(save_home_section(design, key, node))[key]


@management_required
@require_POST
@never_cache
def page_builder_preview(request, page_id):
    page = builder_page(request, PageContent, page_id)
    if request.POST.get("version") != page.updated_at.isoformat():
        return HttpResponseBadRequest("Страница изменилась. Обновите редактор.", content_type="text/plain")
    structure, design = page.working_blocks()
    key = request.POST.get("block")
    try:
        if not page.is_custom and page.page == PageContent.PAGE_HOME and key in HOME_SECTIONS:
            design = save_home_section(design, key, _edited_system_block(design, key, request.POST))
        else:
            rows = {row["path"]: row for row in _block_rows(structure)}
            row = rows.get(key)
            if not row or row["node"].get("type") not in BLOCK_LABELS:
                raise ValueError("Блок не найден. Обновите редактор.")
            _block_update(row["node"], request.POST)
    except ValueError as error:
        return HttpResponseBadRequest(str(error), content_type="text/plain")

    path, _, query = _page_preview_url(page).partition("?")
    storefront = copy.copy(request)
    storefront.method = "GET"
    storefront.path = storefront.path_info = path
    storefront.GET = QueryDict(query, mutable=True)
    storefront.GET["preview_builder"] = "1"
    storefront.META = {**request.META, "REQUEST_METHOD": "GET", "QUERY_STRING": storefront.GET.urlencode()}
    storefront.resolver_match = resolve(path)
    storefront.block_preview_overlay = (page.pk, structure, design)
    match = storefront.resolver_match
    response = match.func(storefront, *match.args, **match.kwargs)
    response["X-Frame-Options"] = "SAMEORIGIN"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@management_required
@require_http_methods(["GET", "POST"])
def page_builder(request, page_id):
    url = reverse("management_page_blocks", args=[page_id])
    if request.path != url:
        return redirect(url)
    if request.method == "POST":
        try:
            with transaction.atomic():
                page = builder_page(request, PageContent.objects.select_for_update(), page_id)
                if request.POST.get("version") != page.updated_at.isoformat():
                    raise ValueError("Страница уже изменена. Повторите действие с актуальной версией.")
                structure, design = page.working_blocks()
                home = not page.is_custom and page.page == "home"
                action = request.POST.get("action")
                if action not in {"edit", "save_block", "publish", "restore"}:
                    raise ValueError("Структура страницы защищена. Можно редактировать только существующие блоки.")
                if action in {"publish", "restore"} and set(request.POST) - (EDITOR_FIELDS | {"revision"}):
                    raise ValueError("Для этой операции нельзя передавать содержимое или структуру блоков.")
                selected = ""
                fields = ["draft_structure", "draft_design", "updated_at"]
                if (page.published_structure or page.published_design) and not page.builder_revisions.exists():
                    BuilderRevision.objects.create(
                        page=page, structure=copy.deepcopy(page.published_structure),
                        design=_history_design(page.published_design, home=home), label="Исходная опубликованная версия",
                        created_by=request.user,
                    )
                if action == "restore":
                    revision_id = request.POST.get("revision", "")
                    if not revision_id.isdecimal() or len(revision_id) >= 19:
                        raise ValueError("Выберите версию для восстановления.")
                    revision = get_object_or_404(page.builder_revisions, pk=revision_id)
                    structure, design = _restored_draft(page, revision)
                elif action == "publish":
                    page.published_structure, page.published_design = _publishable_blocks(page, structure, design)
                    fields.extend(["published_structure", "published_design"])
                elif home and request.POST.get("block") in HOME_SECTIONS:
                    selected = request.POST["block"]
                    protected = _edited_system_block(design, selected, request.POST)
                    design = save_home_section(design, selected, protected)
                    if action == "save_block":
                        public_node = home_sections(page.published_design)[selected]
                        _copy_editable_block(public_node, protected)
                        page.published_design = save_home_section(page.published_design, selected, public_node)
                        fields.append("published_design")
                else:
                    rows = {row["path"]: row for row in _block_rows(structure)}
                    requested = rows.get(request.POST.get("block"))
                    if not requested:
                        raise ValueError("Блок не найден. Обновите редактор.")
                    selected = requested["path"]
                    _block_update(requested["node"], request.POST)
                    if action == "save_block":
                        published = copy.deepcopy(page.published_structure)
                        if _apply_block_revision(published, structure, only=selected):
                            page.published_structure = published
                            fields.append("published_structure")
                        else:
                            raise ValueError("Этот блок есть только в прежнем черновике. Его можно сохранить в черновике.")
                page.draft_structure, page.draft_design = structure, design
                page.save(update_fields=fields)
                label = {"publish": "Опубликованная версия", "save_block": "Публикация одного блока",
                         "restore": "Восстановленная версия"}.get(action, "Черновик")
                publication = action in {"publish", "save_block"}
                BuilderRevision.objects.create(
                    page=page, structure=page.published_structure if publication else structure,
                    design=_history_design(page.published_design if publication else design, home=home),
                    label=label, created_by=request.user,
                )
                log_change(request, page, CHANGE, label)
        except ValueError as error:
            messages.error(request, str(error))
            block = request.POST.get("block", "")
            if re.fullmatch(r"[0-9.]{1,30}", block) or block in HOME_SECTIONS:
                url += f"?block={block}"
        else:
            messages.success(request, {"publish": "Блоки опубликованы.",
                                       "save_block": "Блок сохранён и опубликован."}.get(action, "Черновик сохранён."))
            if selected:
                url += f"?block={selected}"
        return redirect(url)

    page = builder_page(request, PageContent, page_id)
    structure, design = page.working_blocks()
    rows = {row["path"]: row for row in _block_rows(structure)}
    selected_path = request.GET.get("block")
    home_rows = {}
    if not page.is_custom and page.page == "home":
        home_rows = {
            key: {"path": key, "node": node, "label": HOME_SECTIONS[key][0], "fixed": True}
            for key, node in home_sections(design).items()
        }
    selected = rows.get(selected_path) or home_rows.get(selected_path)
    kind = selected["node"].get("type") if selected else None
    fields, styles = [], []
    image = None
    if isinstance(kind, str) and kind in BLOCK_LABELS:
        node = selected["node"]
        content = node.get("content") if isinstance(node.get("content"), dict) else {}
        style_values = stored_block_styles(node)
        for key in EDITABLE_TEXT_FIELDS.get(kind, ()):
            fields.append((key, BLOCK_FIELD_LABELS[key], content.get(key, "")))
        if image_key := IMAGE_FIELDS.get(kind):
            image = {"url": _revision_image_url(kind, image_key, content.get(image_key, ""))}
        styles = [(key, label, style_values.get(key, "")) for key, label in _editor_styles(kind).items()]
    can_publish = bool(selected) and (
        selected.get("fixed") or _apply_block_revision(copy.deepcopy(page.published_structure), structure, only=selected_path)
    )
    preview = _page_preview_url(page)
    return render(request, "store/management/page_blocks.html", {
        "section": "pages", "content_section": "blocks", "page": page, "rows": rows.values(),
        "home_rows": home_rows.values(), "selected": selected, "block_version": page.updated_at.isoformat(),
        "block_fields": fields, "block_styles": styles, "block_fonts": BLOCK_FONTS, "block_image": image,
        "block_can_publish": can_publish,
        "has_draft": _publishable_blocks(page, structure, design) != (page.published_structure, page.published_design),
        "preview_url": preview.partition("?")[0],
        "draft_preview_url": preview + ("&" if "?" in preview else "?") + "preview_builder=1" if preview else "",
        "revisions": page.builder_revisions.all()[:30],
    })


@management_required
@require_POST
def page_builder_save(request, page_id):
    builder_page(request, PageContent, page_id)
    return HttpResponseBadRequest("Массовая замена блоков отключена. Редактируйте существующие блоки по одному.")


@management_required
@require_POST
@transaction.atomic
def page_builder_restore(request, page_id, revision_id):
    page = builder_page(request, PageContent.objects.select_for_update(), page_id)
    revision = get_object_or_404(BuilderRevision, pk=revision_id, page=page)
    if request.POST.get("version") != page.updated_at.isoformat():
        return HttpResponseBadRequest("Страница изменилась. Обновите редактор.")
    if set(request.POST) - {"csrfmiddlewaretoken", "version"}:
        return HttpResponseBadRequest("Восстановление принимает только ссылку на сохранённую версию.")
    page.draft_structure, page.draft_design = _restored_draft(page, revision)
    BuilderRevision.objects.create(
        page=page, structure=page.draft_structure,
        design=_history_design(page.draft_design, home=not page.is_custom and page.page == PageContent.PAGE_HOME),
        label="Восстановленная версия", created_by=request.user,
    )
    page.save(update_fields=["draft_structure", "draft_design", "updated_at"])
    log_change(request, page, CHANGE, f"Восстановлена версия конструктора от {revision.created_at:%Y-%m-%d %H:%M}")
    return JsonResponse({"saved": True, "structure": page.draft_structure, "design": page.draft_design})

@management_required
@management_editor
def field_form(request, field_id=None):
    if field_id is None and request.GET.get("editor") == "rows" and request.method == "GET":
        return product_attribute_rows(request)
    if request.GET.get("editor") == "product":
        return product_attribute_definition(request, field_id)
    field = get_object_or_404(AttributeDefinition, pk=field_id) if field_id else None

    if request.method == "POST":
        form = AttributeDefinitionForm(request.POST, instance=field)
        if form.is_valid():
            field = form.save()
            log_change(request, field, ADDITION if field_id is None else CHANGE, "Поле сохранено через CMS")
            messages.success(request, "Поле сохранено.")
            return editor_saved(request, redirect("management_fields"), edit_url=reverse("management_field_edit", args=[field.pk]))
        messages.error(request, "Проверьте ошибки в форме.")
    else:
        form = AttributeDefinitionForm(instance=field)

    return render(
        request,
        "store/management/field_form.html",
        {
            "section": "fields",
            "field": field,
            "form": form,
        },
    )


def product_attribute_rows(request):
    from store.cms_forms import DynamicProductFieldsForm

    product_id = request.GET.get("product")
    ids = request.GET.getlist("field")
    if any(not key.isascii() or not key.isdecimal() or len(key) > 18
           for key in [*ids, *([product_id] if product_id else [])]):
        return JsonResponse({"error": "Некорректный идентификатор."}, status=400)
    product = get_object_or_404(Product, pk=product_id) if product_id else None
    dynamic = DynamicProductFieldsForm(
        product=product, definitions=AttributeDefinition.objects.filter(pk__in=ids),
    )
    return JsonResponse({"rows": {
        field.name[6:]: render_to_string("store/management/product_attribute.html", {"field": field}, request=request)
        for field in dynamic
    }})


@transaction.atomic
def product_attribute_definition(request, field_id):
    from store.cms_forms import DynamicProductFieldsForm

    field = get_object_or_404(AttributeDefinition.objects.select_for_update(), pk=field_id) if field_id else None
    product_id = request.GET.get("product")
    if product_id and (not product_id.isascii() or not product_id.isdecimal() or len(product_id) > 18):
        return JsonResponse({"error": "Некорректный идентификатор товара."}, status=400)
    product = get_object_or_404(Product, pk=product_id) if product_id else None
    if request.method == "GET":
        form = AttributeDefinitionForm(prefix="definition", instance=field)
    elif request.method == "POST":
        form = AttributeDefinitionForm(request.POST, prefix="definition", instance=field)
        same_type = field.value_type if field else None
        valid = form.is_valid()
        if field_id and request.POST.get("confirm_global") != "1":
            form.add_error(None, "Подтвердите изменение для всех товаров.")
        draft_values = request.POST.getlist("draft_value")
        if draft_values and valid:
            if form.cleaned_data["value_type"] != same_type:
                form.add_error("value_type", "Сначала очистите черновое значение поля в форме товара.")
            elif same_type == AttributeDefinition.TYPE_CHOICE:
                choices = {choice.strip() for choice in form.cleaned_data["choices_text"].splitlines()}
                if any(value not in choices for value in draft_values):
                    form.add_error("choices_text", "Сохраните варианты, выбранные в текущей форме товара.")
                if len(draft_values) > 1 and form.cleaned_data["filter_type"] != AttributeDefinition.FILTER_MULTIPLE:
                    form.add_error("filter_type", "Оставьте один выбранный вариант в форме товара.")
        if not form.errors:
            try:
                with transaction.atomic():
                    field = form.save()
            except IntegrityError:
                logger.warning("Attribute definition could not be saved from product editor", exc_info=True)
                form.add_error("name", "Не удалось сохранить поле. Проверьте, свободно ли название.")
            else:
                log_change(request, field, CHANGE if field_id else ADDITION, "Поле сохранено из карточки товара")
                dynamic = DynamicProductFieldsForm(
                    product=product, definitions=AttributeDefinition.objects.filter(pk=field.pk),
                )
                html = render_to_string(
                    "store/management/product_attribute.html", {"field": dynamic[f"field_{field.pk}"]}, request=request,
                )
                return JsonResponse({"id": field.pk, "name": field.name, "html": html})
    else:
        return JsonResponse({"error": "Метод запроса не поддерживается."}, status=405)
    html = render_to_string(
        "store/management/product_attribute_definition.html", {"field": field, "form": form}, request=request,
    )
    return JsonResponse({"html": html}, status=400 if form.is_bound else 200)
