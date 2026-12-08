import html
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from django.conf import settings

from .home_content import HOME_SECTIONS
from ..uploads import stored_image_url


SAFE_CSS_PROPERTIES = {
    "color", "background-color", "font-family", "font-size", "font-weight",
    "line-height", "text-align", "padding", "padding-top", "padding-right",
    "padding-bottom", "padding-left", "margin", "margin-top", "margin-right",
    "margin-bottom", "margin-left", "width", "height", "min-height", "max-width",
    "border", "border-radius", "box-shadow", "opacity", "display",
    "align-items", "justify-content", "grid-template-columns", "gap",
}

CSS_VALUE_RE = re.compile(r"^[^;<>{}]{0,180}$")


def _safe_builder_url(value, *, image=False):
    value = str(value or "").strip()
    if image:
        value = stored_image_url(value)
    if not value or "\\" in value or any(ord(char) < 32 for char in value):
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if image:
        path = unquote(parsed.path)
        if "%" in path or "\\" in path or {"..", "."}.intersection(path.split("/")):
            return ""
        for base in (settings.MEDIA_URL, settings.STATIC_URL):
            root = urlsplit(base)
            directory = root.path.rstrip("/") + "/"
            if (parsed.scheme, parsed.netloc) == (root.scheme, root.netloc) and path.startswith(directory):
                if base != settings.MEDIA_URL or path.startswith(directory + "site_media/"):
                    return value
        clouds = {urlsplit(settings.CLOUDINARY_URL).hostname, settings.LEGACY_CLOUDINARY_CLOUD_NAME} - {"", None}
        if (parsed.scheme == "https" and parsed.netloc == "res.cloudinary.com"
                and any(path.startswith((f"/{cloud}/image/upload/", f"/{cloud}/video/upload/")) for cloud in clouds)):
            return value
        return ""
    if value.startswith("/") and not value.startswith("//"):
        return value
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return value
    if not image and (value.startswith("#") or (parsed.scheme in {"mailto", "tel"} and parsed.path)):
        return value
    return ""


class BuilderHTMLSanitizer(HTMLParser):
    allowed_tags = {
        "a", "b", "blockquote", "br", "div", "em", "h2", "h3", "h4",
        "i", "li", "ol", "p", "span", "strong", "u", "ul",
    }
    void_tags = {"br"}
    blocked_tags = {"embed", "form", "iframe", "math", "object", "script", "style", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output = []
        self.open_tags = []
        self.blocked = []

    def handle_starttag(self, tag, attrs):
        if self.blocked:
            if tag in self.blocked_tags:
                self.blocked.append(tag)
            return
        if tag in self.blocked_tags:
            self.blocked.append(tag)
            return
        if tag not in self.allowed_tags:
            return
        safe_attrs = self.safe_attributes(tag, dict(attrs))
        attrs_text = "".join(f' {name}="{html.escape(value, quote=True)}"' for name, value in safe_attrs.items())
        self.output.append(f"<{tag}{attrs_text}>")
        if tag not in self.void_tags:
            self.open_tags.append(tag)

    def safe_attributes(self, tag, attributes):
        safe_attrs = {}
        if tag == "a":
            href = _safe_builder_url(attributes.get("href"))
            if href:
                safe_attrs["href"] = href
            title = attributes.get("title")
            if title:
                safe_attrs["title"] = title[:180]
        return safe_attrs

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in self.allowed_tags and tag not in self.void_tags:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
            return
        if tag in self.void_tags:
            return
        if tag not in self.open_tags:
            return
        while self.open_tags:
            open_tag = self.open_tags.pop()
            self.output.append(f"</{open_tag}>")
            if open_tag == tag:
                break

    def handle_data(self, data):
        if not self.blocked:
            self.output.append(html.escape(data))

    def get_html(self):
        while self.open_tags:
            self.output.append(f"</{self.open_tags.pop()}>")
        return "".join(self.output)


def filter_block_css(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for key, css_value in value.items():
        key = str(key).strip().lower()
        if key in SAFE_CSS_PROPERTIES:
            css_value = str(css_value).strip()
            if CSS_VALUE_RE.fullmatch(css_value):
                result[key] = css_value
    return result


def _sanitize_html(value, *, limit=10000):
    parser = BuilderHTMLSanitizer()
    parser.feed(str(value or "")[:limit])
    parser.close()
    return parser.get_html()


def sanitize_builder_structure(raw, depth=0, budget=None, used_ids=None, *, stored=False):
    if budget is None:
        budget = [300]
    if used_ids is None:
        used_ids = set()
    if depth > 6 or not isinstance(raw, list) or budget[0] <= 0:
        return []
    result = []
    for index, item in enumerate(raw):
        if budget[0] <= 0:
            break
        budget[0] -= 1
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type", "")).strip().lower()
        if kind not in CREATABLE_BLOCKS:
            continue
        base_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(item.get("id", "")))[:80] or f"block-{index}"
        element_id = base_id
        suffix = 1
        while element_id in used_ids:
            element_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(element_id)
        content = item.get("content", {})
        if not isinstance(content, dict):
            content = {}
        safe_content = {}
        for key in BLOCK_FIELDS.get(kind, ("text",)):
            value = content.get(key)
            if isinstance(value, str):
                if key == "html":
                    safe_content[key] = _sanitize_html(value)
                elif key in {"url", "href", "src"}:
                    safe_content[key] = _safe_builder_url(value, image=kind in {"image", "video"} or key == "src")
                else:
                    safe_content[key] = value[:10000]
        if stored and kind in {"image", "banner"} and type(content.get("media_id")) is int:
            safe_content["media_id"] = content["media_id"]
        styles = safe_block_styles(stored_block_styles(item) if stored else item.get("styles"), kind)
        responsive = item.get("responsive", {})
        if not isinstance(responsive, dict):
            responsive = {}
        css_parts = [f"{key}:{value}" for key, value in styles.items()]
        node = {
            "id": element_id,
            "type": kind,
            "content": safe_content,
            "styles": styles,
            "responsive": {
                f"hidden_{device}": True
                for device in ("mobile", "tablet", "desktop")
                if responsive.get(f"hidden_{device}") is True or (
                    stored and item.get(f"public_hidden_{device}") is True
                )
            },
            "style_css": ";".join(css_parts),
        }
        if kind in BLOCK_GROUPS and "children" in item:
            node["children"] = sanitize_builder_structure(
                item.get("children"), depth + 1, budget, used_ids, stored=stored,
            )
        result.append(node)
    return result


BLOCK_LABELS = dict(zip(
    ("heading", "text", "image", "button", "banner", "slider", "video", "gallery",
     "products", "category", "form", "advantages", "faq", "html", "divider",
     "container", "columns", "section", "link", "icon"),
    ("Заголовок", "Текст", "Изображение", "Кнопка", "Баннер", "Слайдер", "Видео", "Галерея",
     "Товары", "Категории", "Форма", "Преимущества", "Вопросы и ответы", "HTML", "Разделитель",
     "Контейнер", "Колонки", "Секция", "Ссылка", "Иконка"),
))
BLOCK_GROUPS = {"section", "container", "columns", "banner"}
BLOCK_LABELS.update({kind: label for label, kind, _defaults in HOME_SECTIONS.values()})
CREATABLE_BLOCKS = BLOCK_GROUPS | {"heading", "text", "image", "button", "video", "html", "divider", "link"}
PLACEHOLDER_BLOCKS = {"slider", "gallery", "products", "category", "form", "advantages", "faq"}
BLOCK_STYLES = {
    "color": "Цвет текста", "background-color": "Цвет фона", "font-size": "Размер шрифта",
    "font-family": "Шрифт", "font-weight": "Начертание", "text-align": "Выравнивание", "padding": "Внутренний отступ",
    "margin": "Внешний отступ", "min-height": "Минимальная высота",
    "border-radius": "Скругление", "opacity": "Прозрачность",
}
BLOCK_FONTS = (
    ("Arial, Helvetica, sans-serif", "Arial"),
    ("Verdana, sans-serif", "Verdana"),
    ("Georgia, serif", "Georgia"),
    ("Times New Roman, serif", "Times New Roman"),
    ("monospace", "Моноширинный"),
)
STYLE_LENGTH = r"(?:\d{1,3}(?:\.\d{1,4})?|\.\d{1,4})(?:px|rem|em)"
STYLE_RULES = {
    "color": r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{1}|[0-9a-fA-F]{3}|[0-9a-fA-F]{5})?",
    "font-size": r"(?:\d{1,3}(?:\.\d{1,4})?|\.\d{1,4})(?:px|rem)|0",
    "font-weight": r"[1-9]00",
    "text-align": r"left|center|right|justify",
    "padding": rf"(?:{STYLE_LENGTH}|0)(?: (?:{STYLE_LENGTH}|0)){{0,3}}",
    "margin": rf"(?:{STYLE_LENGTH}|0)(?: (?:{STYLE_LENGTH}|0)){{0,3}}",
    "min-height": STYLE_LENGTH + "|0",
    "border-radius": STYLE_LENGTH + "|0",
    "opacity": r"0(?:\.\d{1,4})?|1(?:\.0{1,4})?",
}
STYLE_RULES["background-color"] = STYLE_RULES["color"] + "|transparent"
SPACING_SIDES = ("top", "right", "bottom", "left")
def stored_block_styles(node):
    styles = dict(node["styles"]) if isinstance(node.get("styles"), dict) else {}
    stored_css = node.get("style_css")
    if isinstance(stored_css, str):
        declarations = {}
        for part in stored_css.split(";"):
            key, _, value = part.partition(":")
            if key.strip() and value.strip():
                declarations[key.strip().lower()] = value.strip()
        for key in declarations:
            styles.pop(key, None)
        styles.update(declarations)
    return styles


def applicable_block_styles(kind):
    if kind.startswith("home-"):
        return {}
    typography = {"color", "font-family", "font-size", "font-weight", "text-align"}
    styles = {key: label for key, label in BLOCK_STYLES.items()
              if key not in typography or kind not in {"image", "divider"}}
    return styles


def safe_block_styles(styles, kind):
    allowed = applicable_block_styles(kind)
    if not kind.startswith("home-"):
        for group in ("padding", "margin"):
            allowed.update({f"{group}-{side}": BLOCK_STYLES[group] for side in SPACING_SIDES})
    result = {}
    for key, value in filter_block_css(styles).items():
        if key not in allowed:
            continue
        group, _, side = key.partition("-")
        if key == "font-family":
            valid = value in dict(BLOCK_FONTS)
        elif group in {"padding", "margin"} and side in SPACING_SIDES:
            valid = re.fullmatch(STYLE_LENGTH + "|0", value)
        else:
            valid = re.fullmatch(STYLE_RULES[key], value)
        if valid and all(float(size) <= (240 if unit == "px" else 15)
                         for size, unit in re.findall(r"(\d+(?:\.\d+)?|\.\d+)(px|rem|em)", value)):
            result[key] = value
    return result


BLOCK_FIELDS = {
    "heading": ("text", "level"), "image": ("url", "alt"), "html": ("html",),
    "button": ("text", "url"), "link": ("text", "url"), "video": ("text", "url"),
    "banner": ("text", "src", "alt"), "divider": (),
    "home-heading": ("text",), "home-link": ("text",),
    "home-note": ("text", "description"), "home-banner": ("text", "description", "button"),
    **dict.fromkeys(PLACEHOLDER_BLOCKS, ()),
}
BLOCK_FIELD_LABELS = {"text": "Текст", "level": "Уровень заголовка", "url": "Адрес",
                      "alt": "Описание изображения", "html": "HTML-код", "src": "Адрес изображения",
                      "description": "Описание", "button": "Текст кнопки"}
