HOME_SECTIONS = {
    "home-categories": ("Заголовок раздела категорий", "home-heading", {"text": "Категории"}),
    "home-popular": ("Заголовок популярных товаров", "home-heading", {"text": "Популярные товары"}),
    "home-advantages": ("Заголовок раздела преимуществ", "home-heading", {"text": "Почему выбирают нас"}),
    "home-hero-link": ("Кнопка «Запросить КП» в главном баннере", "home-link", {"text": "Запросить КП"}),
    "home-footer-banner": ("Нижний баннер главной страницы", "home-banner", {
        "text": "Нужна помощь с подбором товара?",
        "description": "Оставьте заявку, и наши специалисты помогут подобрать подходящую продукцию и рассчитать стоимость заказа",
        "button": "Запросить расчет",
    }),
}
ADVANTAGE_DEFAULTS = (
    ("Широкий ассортимент", "Подберите товары для бизнеса и повседневных задач."),
    ("Удобный выбор", "Сравнивайте товары по характеристикам и наличию."),
    ("Оптовые заказы", "Оставьте заявку, чтобы уточнить стоимость нужного объёма."),
    ("Подробные характеристики", "Основные параметры указаны в карточках товаров."),
    ("Помощь с подбором", "Расскажите о задаче, и мы поможем выбрать подходящие товары."),
    ("Согласование условий", "Уточним наличие и условия перед оформлением заказа."),
)
for index, (title, description) in enumerate(ADVANTAGE_DEFAULTS, start=1):
    HOME_SECTIONS[f"home-advantage-{index}"] = (
        f"Преимущество {index}", "home-note", {"text": title, "description": description},
    )


def home_sections(design):
    saved = design.get("home_sections", {}) if isinstance(design, dict) else {}
    if not isinstance(saved, dict):
        saved = {}
    sections = {}
    for key, (_label, kind, defaults) in HOME_SECTIONS.items():
        node = saved.get(key)
        node = node if isinstance(node, dict) else {}
        content = node.get("content")
        content = content if isinstance(content, dict) else {}
        safe_content = {}
        for field, default in defaults.items():
            value = content.get(field)
            text = value.strip() if isinstance(value, str) else ""
            limit = 600 if field == "description" else 80
            if field == "button" or kind == "home-link":
                limit = 32
            safe_content[field] = text[:limit] or default
        sections[key] = {"type": kind, "content": safe_content}
    return sections


def save_home_section(design, key, node):
    design = design if isinstance(design, dict) else {}
    sections = design.get("home_sections")
    return {**design, "home_sections": {**(sections if isinstance(sections, dict) else {}), key: node}}


