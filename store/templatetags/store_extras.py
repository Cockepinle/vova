import json
import re

from django import template

from store.notifications import public_mail_text
from store.services.content_blocks import sanitize_builder_structure
from store.uploads import upload_policy

register = template.Library()
register.simple_tag(upload_policy)
register.filter("public_mail_text", public_mail_text)


@register.filter
def public_content_blocks(structure):
    return sanitize_builder_structure(structure, stored=True)


@register.filter
def responsive_block_css(styles):
    declarations = []
    for key, value in styles.items():
        limit = "12%" if key.startswith("padding") else "8%"
        if key in {"padding", "margin"}:
            values = value.split()
            top = values[0]
            right = values[1] if len(values) > 1 else top
            bottom = values[2] if len(values) > 2 else top
            left = values[3] if len(values) > 3 else right
            right = f"min({right}, {limit})" if right != "0" else right
            left = f"min({left}, {limit})" if left != "0" else left
            value = f"{top} {right} {bottom} {left}"
        elif value != "0" and key in {"padding-left", "padding-right", "margin-left", "margin-right"}:
            value = f"min({value}, {limit})"
        elif key == "font-size" and value != "0":
            value = f"min({value}, max(1.25rem, 12cqi))"
        declarations.append(f"{key}:{value}")
    return ";".join(declarations)


@register.filter
def to_json(value):
    return json.dumps(value, ensure_ascii=False)


@register.filter
def get_item(value, key):
    return value.get(key)


@register.filter
def group_drawer_number(value):
    integer, point, fraction = str(value).partition(".")
    return re.sub(r"(?<=\d)(?=(?:\d{3})+$)", " ", integer) + point + fraction


@register.filter
def phone_href(value):
    phone = re.sub(r"[^\d+]", "", str(value or ""))

    if phone.startswith("8"):
        phone = f"+7{phone[1:]}"
    elif phone.startswith("7"):
        phone = f"+{phone}"

    return phone


DEMO_COPY_REPLACEMENTS = {
    "демо-категорий": "",
    "примеров товаров": "",
    "Демонстрационные размеры и цены. Подтвердите параметры, наличие и стоимость перед оформлением заказа.": "",
    (
        "Короба для отправлений, переезда, хранения и маркетплейсов. "
        "Каталог содержит демонстрационные товары и цены — уточняйте характеристики и условия перед заказом."
    ): "Короба для отправлений, переезда, хранения и маркетплейсов.",
    (
        "Укажите размеры коробки, тип гофрокартона и нужное количество. "
        "Цены и сроки на сайте приведены как демонстрационные примеры."
    ): "Укажите размеры коробки, тип гофрокартона и нужное количество.",
    (
        "Демонстрационный каталог картонных коробок для оптовых заказов. "
        "Проверьте цены, характеристики и реквизиты перед публикацией."
    ): "",
}


@register.filter
def without_demo_copy(value):
    return DEMO_COPY_REPLACEMENTS.get(" ".join(str(value or "").split()), value)
