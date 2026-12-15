from django.urls import reverse

from .access import SECTION_PERMISSIONS, can_preview_builder, has_section_access, preview_page_blocks
from .services.home_content import home_sections
from .models import Category, PageContent, SiteSettings
from .seo import metadata


def site_content(request):
    footer_categories = []
    new_orders_count = 0

    try:
        settings = SiteSettings.get_solo()
        all_pages = list(PageContent.objects.filter(is_visible=True))
        pages = {item.page: item for item in all_pages if not item.is_custom and item.page != PageContent.PAGE_TEAM}
        pages.update({f"custom:{item.slug}": item for item in all_pages if item.is_custom and item.slug})
    except Exception:
        settings = None
        pages = {}
    published_legal = {key for key in ("privacy", "offer") if key in pages}

    try:
        nodes = {}
        for category in Category.tree_rows(visible_only=True):
            node = {"category": category, "children": []}
            nodes[category.pk] = node
            if category.parent_id:
                nodes[category.parent_id]["children"].append(node)
            else:
                footer_categories.append(node)
    except Exception:
        footer_categories = []

    # Missing or hidden CMS records must still allow template fallback values.
    for key, _label in PageContent.PAGE_CHOICES:
        pages.setdefault(key, PageContent(page=key))

    settings = settings or SiteSettings()
    links = []
    if settings.pk:
        for link in settings.links.filter(is_visible=True):
            if link.targets_retired_team(link.url):
                continue
            if link.url == "/" or link.url.startswith(("/?", "/#")):
                link.url = reverse("home") + link.url[1:]
            links.append(link)
    key = request.resolver_match.url_name if request.resolver_match else "home"
    if key == "storefront":
        key = "home"
    if key == "document_page":
        key = request.resolver_match.kwargs.get("slug")
    elif key == "custom_page":
        page = pages.get(f"custom:{request.resolver_match.kwargs.get('slug')}")
        if page:
            pages["custom_page"] = page
    if key == "product_detail":
        key = "catalog"
    management_access = {}
    if key and key.startswith("management_") and request.user.is_staff:
        management_access = {
            section: has_section_access(request.user, section) for section in SECTION_PERMISSIONS
        }
    if management_access.get("orders"):
        from .models import Order
        new_orders_count = Order.objects.filter(status__in=[Order.STATUS_NEW, Order.STATUS_CHECKOUT_STARTED]).count()
    current_page = pages.get(key)
    builder_structure = []
    builder_design = {}
    preview_builder = can_preview_builder(request)
    if preview_builder and current_page and not current_page.pk:
        current_page = PageContent.objects.filter(page=key, is_custom=False).first() or current_page
    if current_page:
        builder_structure, builder_design = (preview_page_blocks(request, current_page) if preview_builder
                                             else (current_page.published_structure, current_page.published_design))
    sections = home_sections(builder_design) if key == "home" else {}
    return {
        "home_categories": sections.get("home-categories"),
        "home_popular": sections.get("home-popular"),
        "home_advantages": sections.get("home-advantages"),
        "home_hero_link": sections.get("home-hero-link"),
        "home_footer_banner": sections.get("home-footer-banner"),
        "home_advantage_items": [node for name, node in sections.items() if name.startswith("home-advantage-")],
        "seo": metadata(request, settings, pages),
        "current_page": current_page,
        "builder_structure": builder_structure if isinstance(builder_structure, list) else [],
        "header_links": [link for link in links if link.location == "header"],
        "footer_links": [link for link in links if link.location == "footer"],
        "social_links": [link for link in links if link.location == "social"],
        "site_settings": settings,
        "published_legal": published_legal,
        "page_content": pages,
        "footer_categories": footer_categories,
        "new_orders_count": new_orders_count,
        "management_access": management_access,
    }
