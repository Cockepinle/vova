"""Run with python tests/responsive_routes.py in a project environment with Playwright.

The audit creates its own SQLite database, media directory, and loopback server.
PAKLINE_AUDIT_ENGINES selects engines (default: chromium).
PAKLINE_AUDIT_PATH can limit the layout pass to paths containing a substring.
"""
import base64
import json
import os
import re
from pathlib import Path
import sys
import traceback
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

scratch = TemporaryDirectory()
os.environ.update(
    DJANGO_SETTINGS_MODULE="vova.settings", DJANGO_SKIP_DOTENV="1", DATABASE_URL="", DEBUG="1",
    SECRET_KEY="isolated-responsive-audit", CLOUDINARY_URL="", VERCEL="",
    MEDIA_ROOT=scratch.name, MEDIA_URL="/media/",
    ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)

import django
from django.conf import settings

assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
settings.DATABASES["default"]["NAME"] = str(Path(scratch.name) / "audit.sqlite3")
django.setup()

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import Client
from django.test.runner import DiscoverRunner
from django.urls import reverse
from playwright.sync_api import Error as BrowserError, expect, sync_playwright

from store.models import (
    AttributeDefinition, CartItem, Category, CustomerProfile, CustomerRequest, DeliveryMethod, Employee, FavoriteItem,
    Order, OrderItem, PageContent, PaymentMethod, Product, ProductImage, Promotion,
    SiteMedia, SiteSettings, VariantGroup,
)
from store.test_media_uploads import image_file


# One 16x16 frame keeps media layout checks independent of the network and of ffmpeg.
AUDIT_VIDEO = base64.b64decode(
    "GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwH/////////EU2bdKtNu4tTq4QV"
    "SalmU6yBoU27i1OrhBZUrmtTrIHLTbuMU6uEElTDZ1OsggEc7AEAAAAAAABoAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmpSrXsYMPQkBNgIxMYXZmNjEuMS4xMDBXQYxM"
    "YXZmNjEuMS4xMDAWVK5rzK4BAAAAAAAAQ9eBAXPFiKHyKNTfudBDnIEAIrWcg3VuZIiBAIaFVl9WUDmD"
    "gQEj44OEAmJaAOCUsIEQuoEQmoECVbCIVbeBAlW4gQISVMNn2nNzn2PAgGfImUWjh0VOQ09ERVJEh4xM"
    "YXZmNjEuMS4xMDBzc7VjwItjxYih8ijU37nQQ2fIpEWjh0VOQ09ERVJEh5dMYXZjNjEuMy4xMDAgbGli"
    "dnB4LXZwOR9DtnWr54EAo6aBAACAgkmDQgAA8AD2ADgkHBhKAAAgIABMh9hDP//6gCD/+lJjAA=="
)

VIEWPORTS = [
    (2560, 1440), (1920, 1080), (1440, 900), (1366, 768), (1280, 800),
    (1100, 768), (1024, 768), (960, 900), (900, 768), (850, 768), (800, 900),
    (768, 768), (720, 900), (683, 768), (640, 900), (600, 768),
    (820, 1180), (768, 1024), (430, 932), (414, 896), (390, 844),
    (375, 812), (360, 800), (320, 568),
    (667, 375), (852, 393), (932, 430),
]
# Desktop zoom changes the effective CSS viewport while keeping the window size.
ZOOM_VIEWPORTS = [(round(1366 / scale), round(768 / scale)) for scale in (1, 1.25, 1.5, 2)]
SWEEP_VIEWPORTS = [(width, 800) for width in range(2560, 319, -37)] + [(320, 800)]
LAYOUT = """() => {
  const doc = document.documentElement;
  const containers = [doc, ...document.querySelectorAll('.header-inner, .catalog-content, .contact-layout, .mgmt-main, .record-table-wrap, .checkout-panel, .cart-panel, .drawer-panel, .modal-card, .media-picker-dialog, .catalog-toolbar-row, .catalog-card-buy, .product-detail-purchase, .bulk-bar, .form-actions, .management-editor, .builder-public-page [data-builder-block]')];
  const overflow = containers.filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 2 &&
    !el.closest('[aria-hidden="true"], [hidden]') &&
    !(el.classList.contains('record-table-wrap') && ['auto','scroll'].includes(getComputedStyle(el).overflowX))).map(el => {
      const bounds = el.getBoundingClientRect();
      const suspects = [...el.querySelectorAll('*')].filter(item => {
        const box = item.getBoundingClientRect();
        return box.width && box.right > bounds.right + 2 &&
          !item.closest('.table-wrap, .product-gallery-track, .gallery-thumbnails, .nav-icon-defs') &&
          (location.pathname.startsWith('/admin/') || !item.closest('[aria-hidden="true"]'));
      }).slice(0, 8).map(item => [item.tagName + '.' + (item.getAttribute('class') || ''), item.id,
        Math.round(item.getBoundingClientRect().right)]);
      if (!suspects.length) {
        suspects.push(...[...el.querySelectorAll('*')].filter(item => item.clientWidth && item.scrollWidth > item.clientWidth + 8)
          .slice(0, 14).map(item => [item.tagName, item.id, item.getAttribute('class'), item.clientWidth,
            item.scrollWidth, getComputedStyle(item).overflowX]));
      }
      return [el.tagName + '.' + el.className, el.clientWidth, el.scrollWidth, suspects];
    });
  const buttonGroups = document.querySelectorAll(
    '.header-inner, .catalog-toolbar-row, .catalog-mobile-filters, .product-buy-row, ' +
    '.card-cart-actions, .mgmt-topbar, .bulk-bar, .account-profile-actions, .checkout-sticky-footer, .cookie-actions'
  );
  for (const group of buttonGroups) {
    if (group.closest('[aria-hidden="true"], [hidden]')) continue;
    const items = [...group.children].filter(element => {
      const style = getComputedStyle(element);
      return element.offsetWidth && element.offsetHeight && style.visibility === "visible" &&
        !["absolute", "fixed"].includes(style.position);
    });
    for (const [index, item] of items.entries()) {
      const box = item.getBoundingClientRect();
      for (const sibling of items.slice(index + 1)) {
        const other = sibling.getBoundingClientRect();
        if (Math.min(box.right, other.right) - Math.max(box.left, other.left) > 2 &&
            Math.min(box.bottom, other.bottom) - Math.max(box.top, other.top) > 2) {
          overflow.push(["Overlapping controls", group.className, item.className, sibling.className]);
        }
      }
    }
  }
  return overflow;
}"""


class ResponsiveAudit(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        users = get_user_model()
        PaymentMethod.objects.get_or_create(
            code="invoice", defaults={"kind": PaymentMethod.KIND_INVOICE, "name": "Безналичный расчет (Юр. лицо)"},
        )
        PaymentMethod.objects.get_or_create(
            code="cash", defaults={"kind": PaymentMethod.KIND_CASH, "name": "Оплата курьеру наличными"},
        )
        DeliveryMethod.objects.get_or_create(
            code="pickup", defaults={"kind": DeliveryMethod.KIND_PICKUP, "name": "Самовывоз"},
        )
        self.staff = users.objects.create_superuser("audit-admin", "admin@example.test", "audit-password")
        self.editor = users.objects.create_user("audit-editor", is_staff=True)
        self.customer = users.objects.create_user("buyer@example.test", "buyer@example.test", "audit-password")
        CustomerProfile.objects.create(user=self.customer, company="Компания из профиля", inn="7701234567")
        self.category = Category.objects.create(name="Audit packaging")
        self.subcategory = Category.objects.create(name="Audit subcategory", parent=self.category)
        self.field = AttributeDefinition.objects.create(name="Material", value_type="choice", choices=["Cardboard"])
        self.category.filter_attributes.add(self.field)
        self.group = VariantGroup.objects.create(name="Audit variants")
        self.group.attributes.add(self.field)
        self.product = Product.objects.create(
            category=self.category, variant_group=self.group, name="Audit Box " + "W" * 75,
            sku="AUD-01", price=125, stock_quantity=100, status=Product.STATUS_PUBLISHED,
            min_quantity=2,
        )
        self.product.image.save("cover.png", image_file("cover.png"))
        linked = ProductImage.objects.create(product=self.product)
        linked.image.save("detail.png", image_file("detail.png"))
        self.product.attributes.create(attribute=self.field, value_choice="Cardboard")
        self.employee = Employee.objects.create(name="Audit Employee", role="Sales", status=Employee.STATUS_PUBLISHED)
        self.quote = CustomerRequest.objects.create(name="Audit Buyer", email="buyer@example.test", text="Boxes needed")
        self.media = SiteMedia.objects.create(title="Audit photo", file=image_file("photo.webp", "WEBP"))
        self.category.image_media = self.media
        self.category.save(update_fields=["image_media"])
        self.order = Order.objects.create(user=self.customer, full_name="Audit Buyer", email="buyer@example.test", total=250)
        OrderItem.objects.create(order=self.order, product=self.product, product_name=self.product.name, quantity=2, price=125, line_total=250)
        self.promotion = Promotion.objects.create(title="Audit promotion")
        self.promotion.products.add(self.product)
        video_name = default_storage.save("site_media/audit.webm", ContentFile(AUDIT_VIDEO))
        self.page = PageContent.objects.create(
            page="custom-audit", is_custom=True, slug="audit-page", title="Audit page", is_visible=True, content_text="Audit content",
            draft_structure=[{"id": "image-audit", "type": "image", "content": {"url": self.media.file.url}}],
            published_structure=[{
                "id": "audit-columns", "type": "columns", "styles": {"padding": "16px 180px"},
                "children": [
                    {"id": "audit-banner", "type": "banner", "content": {"src": self.media.file.url, "text": "Баннер"}},
                    {"id": "audit-heading", "type": "heading", "content": {"text": "Длинное название " * 7}},
                    {"id": "audit-text", "type": "text", "content": {"text": "Текст " * 25}},
                    {"id": "audit-image", "type": "image", "content": {"url": self.media.file.url}},
                    {"id": "audit-button", "type": "button", "content": {"url": "/catalog/", "text": "Открыть каталог"}},
                    {"id": "audit-link", "type": "link", "content": {"url": "/documents/offer/", "text": "Документ"}},
                    {"id": "audit-html", "type": "html", "content": {"html": "<p>" + "ДлинноеСлово" * 20 + "</p>"}},
                    {"id": "audit-divider", "type": "divider"},
                    {"id": "audit-video", "type": "video", "content": {"url": default_storage.url(video_name)}},
                ],
            }],
        )
        site = SiteSettings.get_solo()
        site.show_header_cta = True
        site.site_name = "PakLine " + "X" * 36
        site.header_phone = "+7 (999) 123-45-67"
        site.header_email = "long-commercial-contact@pakline.example"
        site.save(update_fields=["show_header_cta", "site_name", "header_phone", "header_email"])

    def public_routes(self):
        return [
            "/", reverse("catalog_categories"), reverse("catalog"), reverse("catalog") + "?category=" + self.category.slug,
            reverse("catalog") + "?category=" + self.subcategory.slug,
            reverse("catalog") + "?q=Audit", reverse("product_detail", args=[self.product.slug]),
            reverse("promotions"), reverse("promotion_detail", args=[self.promotion.pk]), reverse("contacts"),
            reverse("home"), reverse("account_sign_in"),
            reverse("document_page", args=["privacy"]), reverse("document_page", args=["offer"]),
            reverse("custom_page", args=[self.page.slug]), reverse("management_login"), reverse("admin_login"),
        ]

    def cms_routes(self):
        routes = [
            ("dashboard",), ("products",), ("product_new",), ("product_edit", self.product.pk), ("product_import",),
            ("variant_groups",), ("variant_group_new",), ("variant_group_edit", self.group.pk),
            ("customers",), ("customer_detail", self.customer.pk),
            ("users",), ("user_new",), ("user_edit", self.editor.pk),
            ("promotions",), ("promotion_new",), ("promotion_edit", self.promotion.pk),
            ("payment_methods",), ("payment_method_new",), ("payment_method_edit", PaymentMethod.objects.first().pk),
            ("delivery_methods",), ("delivery_method_new",), ("delivery_method_edit", DeliveryMethod.objects.first().pk),
            ("orders",), ("order_detail", self.order.pk),
            ("categories",), ("category_new",), ("category_edit", self.category.pk),
            ("employees",), ("employee_new",), ("employee_detail", self.employee.pk), ("employee_edit", self.employee.pk),
            ("fields",), ("field_new",), ("field_edit", self.field.pk),
            ("media",), ("media_replace", self.media.pk), ("settings",), ("requests",), ("request_detail", self.quote.pk),
            ("pages",), ("page_new",), ("page_edit", self.page.pk), ("page_blocks", self.page.pk),
        ]
        urls = [reverse(f"management_{name}", args=args) for name, *args in routes]
        urls += [
            reverse("management_request_detail", args=[self.quote.pk]) + "?edit=1",
            reverse("management_settings") + "?tab=brand",
            *(reverse("management_page_edit", args=[PageContent.objects.get(page=key).pk]) for key in ("privacy", "offer")),
            *(reverse("management_pages") + f"?section={section}" for section in ("texts", "images", "banners", "blocks", "legal")),
            *(reverse("management_page_edit", args=[self.page.pk]) + f"?tab={tab}" for tab in ("banners", "images", "properties", "seo")),
            reverse("management_page_blocks", args=[self.page.pk]) + "?block=0",
            reverse("management_page_builder", args=[self.page.pk]),
        ]
        return urls

    def check_navigation(self, page):
        page.goto(self.live_server_url + "/")
        for width in (768, 1024, 1440):
            page.set_viewport_size({"width": width, "height": 844})
            contact = page.locator(".header-contact")
            expect(contact.locator("a").first).to_have_css("font-size", "16px")
            expect(contact.locator("a").last).to_have_css("font-size", "14px")
            expect(contact.locator("a").first).to_have_attribute("href", "tel:+79991234567")
            expect(contact.locator("a").last).to_have_attribute("href", "mailto:long-commercial-contact@pakline.example")
            assert not page.evaluate(LAYOUT), (width, page.evaluate(LAYOUT))

        for route in ("home", "catalog", "contacts", "promotions"):
            page.goto(self.live_server_url + reverse(route))
            for width in (320, 360, 375, 390, 414, 430):
                page.set_viewport_size({"width": width, "height": 844})
                page.locator(".mobile-menu-toggle").click()
                active = page.locator(".main-nav > a[aria-current=page]")
                expect(active).to_have_count(1)
                expect(active).to_have_attribute("href", reverse(route))
                expect(active.locator("span")).to_have_css("text-decoration-line", "underline")
                expect(page.locator(".mobile-nav-contact a").last).to_have_attribute(
                    "href", "mailto:long-commercial-contact@pakline.example",
                )
                assert active.evaluate("(el) => { const a=el.getBoundingClientRect(), b=el.firstElementChild.getBoundingClientRect(); return Math.abs(a.left+a.width/2-b.left-b.width/2)<1 && getComputedStyle(el, '::after').content==='none'; }")
                page.keyboard.press("Escape")

    def django_admin_routes(self):
        routes = [reverse("admin:index")]
        for model, model_admin in admin.site._registry.items():
            prefix = f"admin:{model._meta.app_label}_{model._meta.model_name}"
            routes.append(reverse(f"{prefix}_changelist"))
            if model_admin.has_add_permission(self.admin_request):
                routes.append(reverse(f"{prefix}_add"))
            obj = model._default_manager.first()
            if obj is not None and model_admin.get_queryset(self.admin_request).filter(pk=obj.pk).exists():
                routes.append(reverse(f"{prefix}_change", args=[obj.pk]))
        return routes

    def audit(self, page, paths, failures):
        for path in paths:
            if os.environ.get("PAKLINE_AUDIT_PATH", "") not in path:
                continue
            response = page.goto(self.live_server_url + path, wait_until="domcontentloaded", timeout=30000)
            if not response or response.status != 200:
                failures.append((path, response.status if response else "no response"))
                continue
            builder_path = reverse("custom_page", args=[self.page.slug])
            if path == builder_path:
                expect(page.locator(".builder-columns")).to_have_count(1)
                expect(page.locator(".builder-columns > [data-builder-block]")).to_have_count(9)
            key_paths = {"/", reverse("catalog"), reverse("catalog_categories"),
                         builder_path, reverse("management_products"),
                         reverse("management_product_edit", args=[self.product.pk]), reverse("management_settings")}
            viewports = VIEWPORTS + ZOOM_VIEWPORTS + SWEEP_VIEWPORTS if path in key_paths else VIEWPORTS
            for width, height in dict.fromkeys(viewports):
                page.set_viewport_size({"width": width, "height": height})
                if overflow := page.evaluate(LAYOUT):
                    failures.append((path, f"{width}x{height}", overflow))
                if path == builder_path:
                    builder_width = page.locator(".builder-columns").evaluate("""el => {
                      const style = getComputedStyle(el);
                      return [el.offsetWidth, parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)];
                    }""")
                    if builder_width[1] >= builder_width[0] / 2:
                        failures.append((path, f"{width}x{height}", "Builder columns lost their content width"))

    def capture(self, page, name):
        if output := os.environ.get("PAKLINE_AUDIT_SCREENSHOTS"):
            directory = Path(output)
            directory.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=directory / f"{name}.png", animations="disabled")

    def choose_status(self, select, value):
        if select.is_visible():
            select.select_option(value)
        else:
            label = select.locator(f'option[value="{value}"]').text_content()
            dropdown = select.locator("xpath=following-sibling::details[1]")
            dropdown.locator("summary").click()
            dropdown.get_by_role("button", name=label, exact=True).click()
        expect(select).to_have_value(value)

    def favorite_navigation(self, page):
        page.set_viewport_size({"width": 393, "height": 852})
        page.goto(self.live_server_url + reverse("catalog") + "?category=" + self.category.slug)
        page.wait_for_function("typeof window.toggleFavoriteProduct === 'function'")
        first = page.locator(".catalog-card .favorite-button").first
        with page.expect_response(lambda response: response.url.endswith("/favorites/toggle/")) as response:
            first.click()
        assert response.value.ok
        nav = page.locator(".mobile-actions")
        nav.locator(".js-favorites-open").click()
        favorite = page.locator(".favorite-item").first
        expect(favorite).to_be_visible()
        expect(nav.locator(".js-favorites-open")).to_have_attribute("aria-expanded", "true")
        expect(nav).to_be_visible()
        for width, height in ((320, 568), (667, 375), (852, 393), (932, 430), (393, 852)):
            page.set_viewport_size({"width": width, "height": height})
            expect(nav).to_be_visible()
            assert not page.evaluate(LAYOUT)
            page.wait_for_function("""() => {
                const drawer = document.querySelector(".favorites-drawer").getBoundingClientRect();
                const bar = document.querySelector(".mobile-actions").getBoundingClientRect();
                return drawer.bottom <= bar.top + 1;
            }""")
        add = favorite.locator(".favorite-add-cart")
        remove = favorite.locator(".favorite-remove-cart")
        expect(remove).to_be_hidden()
        add.click()
        expect(add).to_have_text("В корзине")
        expect(remove).to_be_visible()
        expect(nav.locator("[data-cart-count]")).to_have_text("1")
        expect(nav.locator("[data-mobile-cart-total]")).to_have_text("250 ₽")
        self.capture(page, "mobile-favorites")
        remove.click()
        expect(add).to_have_text("В корзину")
        expect(remove).to_be_hidden()
        expect(nav.locator("[data-cart-count]")).to_have_text("0")
        expect(nav.locator("[data-mobile-cart-total]")).to_have_text("0 ₽")
        expect(favorite).to_be_visible()
        expect(nav.locator(".favorite-count")).to_have_text("1")
        nav.locator(".account-link-control").click()
        expect(page.locator(".account-page")).to_be_visible()
        expect(nav.locator(".account-link-control")).to_have_attribute("aria-current", "page")
        expect(page.locator(".favorites-drawer")).to_be_hidden()
        self.capture(page, "mobile-profile")
        page.set_viewport_size({"width": 852, "height": 393})
        nav.locator(".js-cart-open").click()
        expect(page.locator(".cart-drawer")).to_be_visible()
        expect(page.locator(".account-page")).to_be_visible()
        nav.locator(".js-favorites-open").click()
        expect(favorite).to_be_visible()

    def category_and_promotions(self, page):
        page.set_viewport_size({"width": 393, "height": 852})
        page.goto(self.live_server_url + reverse("management_categories"))
        root = page.locator(f'tr[data-category-id="{self.category.pk}"]')
        child = page.locator(f'tr[data-category-id="{self.subcategory.pk}"]')
        root.locator("[data-category-branch]").click()
        expect(child).to_be_visible()
        expect(root.locator(".category-tree-name img")).to_be_visible()
        page.locator("[data-category-select-all]").check()
        expect(child.locator('[name="ids"]')).to_be_checked()
        root.locator("[data-category-branch]").click()
        expect(child).to_be_hidden()
        selected = page.locator("[data-category-bulk]").evaluate(
            '(form) => new FormData(form).getAll("ids")'
        )
        assert str(self.category.pk) in selected
        assert str(self.subcategory.pk) not in selected
        root.locator("[data-category-branch]").click()
        for width, height in ((320, 568), (667, 375), (393, 852)):
            page.set_viewport_size({"width": width, "height": height})
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
            title = root.locator(".category-tree-name .record-link").bounding_box()
            assert title["width"] >= 75, (width, title, root.bounding_box())
            status = root.locator("[data-publication-action]")
            expect(status).to_be_visible()
            assert status.bounding_box()["width"] >= 32
            assert not page.evaluate(LAYOUT)
        self.capture(page, "mobile-categories")
        status = root.locator("[data-publication-action]")
        status.click()
        expect(status).to_have_attribute("data-published", "hidden")
        page.goto(self.live_server_url + reverse("management_product_edit", args=[self.product.pk]))
        picker = page.locator("[data-product-promotions]")
        option = picker.get_by_role("checkbox", name=re.compile(self.promotion.title))
        expect(option).to_be_checked()
        picker.locator("input[type=search]").fill("no match")
        expect(option).to_be_hidden()
        picker.locator("input[type=search]").fill("Audit")
        expect(option).to_be_visible()
        option.uncheck()
        page.get_by_role("button", name="Сохранить", exact=True).click()
        expect(page.get_by_text("Товар сохранён.")).to_be_visible()
        expect(option).not_to_be_checked()

    def public_actions(self, page):
        page.set_viewport_size({"width": 320, "height": 390})
        page.goto(self.live_server_url + "/")
        page.locator(".mobile-menu-toggle").click()
        expect(page.locator(".main-nav")).to_be_visible()
        expect(page.locator(".mobile-nav-cta")).to_be_visible()
        assert page.locator(".main-nav").bounding_box()["y"] >= 0
        page.keyboard.press("Escape")
        expect(page.locator(".main-nav")).to_be_hidden()
        expect(page.locator(".mobile-menu-toggle")).to_be_focused()
        page.locator(".js-cookie-settings").click()
        expect(page.locator(".cookie-panel")).to_be_visible()
        page.locator(".cookie-submit").click()
        expect(page.locator(".cookie-modal")).to_have_attribute("aria-hidden", "true")

        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(self.live_server_url + reverse("contacts"))
        request_form = page.locator(".request-form")
        request_form.locator('[name="name"]').fill("Browser Buyer")
        request_form.locator('[name="email"]').fill("quote@example.test")
        request_form.locator('[name="text"]').fill("Two boxes for testing")
        page.route("**/requests/create/", lambda route: route.abort(), times=1)
        request_form.locator('button[type="submit"]').click()
        expect(page.locator(".request-message.is-error")).to_be_visible()
        expect(request_form.locator('[name="text"]')).to_have_value("Two boxes for testing")
        with page.expect_response(lambda response: response.url.endswith("/requests/create/")) as quote_response:
            request_form.locator('button[type="submit"]').click()
        assert quote_response.value.ok
        expect(page.locator(".request-message")).to_be_visible()

        catalog = reverse("catalog") + "?category=" + self.category.slug
        page.goto(self.live_server_url + catalog)
        page.locator(".catalog-category-open").click()
        expect(page.locator(".catalog-mobile-category-tree")).to_have_attribute("aria-hidden", "false")
        page.set_viewport_size({"width": 1024, "height": 844})
        expect(page.locator(".catalog-mobile-category-tree")).to_have_attribute("aria-hidden", "true")
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator(".catalog-filter-open:visible").click()
        filters = page.locator("#catalog-mobile-filter-panel")
        expect(filters).to_have_attribute("aria-hidden", "false")
        filters.locator(f'select[name="filter_{self.field.pk}"]').select_option("Cardboard")
        filters.locator('button[type="submit"]').click()
        page.wait_for_url(re.compile(rf"[?&]filter_{self.field.pk}=Cardboard(?:&|$)"))
        page.locator(".catalog-sort-open").click()
        sort = page.locator("#catalog-mobile-sort-panel")
        expect(sort).to_have_attribute("aria-hidden", "false")
        sort.locator('select[name="sort"]').select_option("price_desc")
        sort.locator('button[type="submit"]').click()
        page.wait_for_url(re.compile(r"[?&]sort=price_desc(?:&|$)"))
        search = page.locator('.catalog-search-mobile input[type="search"]')
        search.fill("AUD-01")
        expect(page.locator(".catalog-search-mobile .catalog-search-suggestion")).to_be_visible()
        search.press("Enter")
        page.wait_for_url(re.compile(r"[?&]q=AUD-01(?:&|$)"))
        expect(page.locator(".catalog-card")).to_have_count(1)

        page.locator(".open-product").first.click()
        expect(page.locator("[data-detail-gallery]")).to_be_visible()
        page.goto(self.live_server_url + "/")
        page.locator(".product-card").first.press("Enter")
        expect(page.locator(".product-modal")).to_have_attribute("aria-hidden", "false")
        for width, height in ((320, 568), (390, 844), (768, 844), (1024, 768)):
            page.set_viewport_size({"width": width, "height": height})
            assert not page.evaluate(LAYOUT), (width, "product modal", page.evaluate(LAYOUT))
        page.keyboard.press("Escape")
        expect(page.locator(".product-modal")).to_have_attribute("aria-hidden", "true")
        page.goto(self.live_server_url + reverse("product_detail", args=[self.product.slug]))
        page.locator(".product-detail-gallery-thumbnail").last.click()
        expect(page.locator(".product-detail-gallery-thumbnail").last).to_have_attribute("aria-current", "true")
        page.locator("[data-detail-gallery-zoom]").click()
        expect(page.locator(".image-lightbox")).to_have_attribute("aria-hidden", "false")
        page.keyboard.press("Escape")
        expect(page.locator(".image-lightbox")).to_have_attribute("aria-hidden", "true")

        page.set_viewport_size({"width": 360, "height": 800})
        page.locator(".mobile-actions .js-favorites-open").click()
        expect(page.locator(".account-page-sign-in")).to_be_visible()
        page.locator('.account-tab[data-tab="register"]').click()
        expect(page.locator(".account-form-register")).to_be_visible()
        page.locator('.account-tab[data-tab="login"]').click()
        page.locator(".account-reset-open").click()
        expect(page.locator(".account-form-reset")).to_be_visible()
        page.locator(".account-back-login").click()
        login = page.locator(".account-form-login")
        login.locator('[name="email"]').fill(self.customer.email)
        login.locator('[name="password"]').fill("wrong-password")
        with page.expect_response(lambda response: response.url.endswith("/account/login/")) as denied:
            login.locator('button[type="submit"]').click()
        assert denied.value.status == 400
        expect(page.locator(".account-message.is-error")).to_be_visible()
        login.locator('[name="password"]').fill("audit-password")
        with page.expect_response(lambda response: response.url.endswith("/account/login/")) as login_response:
            login.locator('button[type="submit"]').click()
        assert login_response.value.ok
        expect(page.locator(".account-current")).to_be_attached()
        page.goto(self.live_server_url + catalog)
        page.locator(".mobile-actions .js-favorites-open").click()
        expect(page.locator(".favorites-drawer")).to_have_attribute("aria-hidden", "false")
        page.keyboard.press("Escape")
        page.locator(".catalog-card .add-to-cart").first.click()
        expect(page.locator(".catalog-card .add-to-cart").first).to_have_text("В корзине")
        page.locator(".mobile-actions .js-cart-open").click()
        expect(page.locator(".cart-drawer")).to_have_attribute("aria-hidden", "false")
        assert not page.evaluate(LAYOUT)
        page.locator(".cart-checkout").click()
        checkout = page.locator(".checkout-panel")
        expect(checkout).to_be_visible()
        expect(page.locator("body")).to_have_class(re.compile("overlay-scroll-locked"))
        for width in (320, 390, 768, 1024):
            page.set_viewport_size({"width": width, "height": 780})
            assert not page.evaluate(LAYOUT), (width, "checkout", page.evaluate(LAYOUT))
        page.set_viewport_size({"width": 360, "height": 800})
        checkout.locator('[name="full_name"]').fill("Browser Buyer")
        checkout.locator('[name="phone"]').fill("+79990001234")
        checkout.locator('[name="email"]').fill(self.customer.email)
        checkout.locator('[name="phone"]').focus()
        page.evaluate("""() => {
            Object.defineProperty(visualViewport, 'height', {configurable: true, value: 430});
            visualViewport.dispatchEvent(new Event('resize'));
        }""")
        expect(page.locator("body")).to_have_class(re.compile("keyboard-open"))
        assert checkout.bounding_box()["height"] <= 431
        page.evaluate("""() => {
            delete visualViewport.height;
            visualViewport.dispatchEvent(new Event('resize'));
        }""")
        expect(page.locator("body")).not_to_have_class(re.compile("keyboard-open"))
        assert not page.evaluate(LAYOUT)
        requisites = checkout.locator("[data-invoice-fields]")
        expect(requisites).to_be_hidden()
        checkout.get_by_label("Безналичный расчет (Юр. лицо)", exact=False).check()
        expect(requisites).to_be_visible()
        expect(checkout.locator('[name="company"]')).to_have_value("Компания из профиля")
        expect(requisites.locator('[name="company_inn"]')).to_have_value("7701234567")
        expect(requisites.locator('[name="company_kpp"]')).to_have_value("")
        for width, height in ((1440, 900), (1024, 768), (683, 768), (768, 1024), (360, 800), (320, 568)):
            page.set_viewport_size({"width": width, "height": height})
            assert not page.evaluate(LAYOUT), (width, "invoice", page.evaluate(LAYOUT))
            expect(checkout.locator(".checkout-submit")).to_be_in_viewport()
        inn = requisites.locator('[name="company_inn"]')
        inn.fill("")
        assert inn.evaluate("field => field.validity.valueMissing")
        inn.fill("0012345678")
        requisites.locator('[name="company_kpp"]').fill("770101001")
        checkout.get_by_label("Оплата курьеру наличными", exact=False).check()
        expect(requisites).to_be_hidden()
        checkout.get_by_label("Безналичный расчет (Юр. лицо)", exact=False).check()
        expect(requisites.locator('[name="company_kpp"]')).to_have_value("770101001")
        before_checkout = page.url
        with page.expect_response(lambda response: response.url.endswith("/cart/checkout/")) as checkout_response:
            checkout.locator(".checkout-submit").click()
        assert checkout_response.value.ok, checkout_response.value.json()
        assert checkout_response.value.json()["payment_url"] == ""
        expect(page.locator(".checkout-drawer")).to_have_attribute("aria-hidden", "true")
        expect(page.locator("[data-store-feedback]")).to_contain_text("Менеджер свяжется с вами для выставления счета на оплату")
        assert page.url == before_checkout
        expect(page.locator("body")).not_to_have_class(re.compile("overlay-scroll-locked"))

    def cms_actions(self, page):
        page.goto(self.live_server_url + reverse("management_dashboard"))
        toggle = page.locator("[data-management-menu-toggle]")
        navigation = page.locator("#management-navigation")
        for width, height in ((1100, 768), (1024, 768), (960, 900), (932, 430), (683, 768), (320, 568)):
            page.set_viewport_size({"width": width, "height": height})
            expect(navigation).to_be_hidden()
            toggle.click()
            expect(navigation).to_be_visible()
            assert not page.evaluate(LAYOUT), (width, page.evaluate(LAYOUT))
            if width == 683:
                self.capture(page, "management-menu-683")
            navigation.locator("summary").first.focus()
            page.keyboard.press("Escape")
            expect(navigation).to_be_hidden()
            expect(toggle).to_be_focused()

        page.goto(self.live_server_url + reverse("management_employee_edit", args=[self.employee.pk]))
        editor = page.locator(".mgmt-form")
        editor.locator('[name="role"]').fill("Browser audit")
        editor.locator('button[type="submit"]').click()
        expect(page.locator(".record-profile")).to_contain_text("Browser audit")
        page.goto(self.live_server_url + reverse("management_request_detail", args=[self.quote.pk]) + "?edit=1")
        editor = page.locator("form.record-detail")
        self.choose_status(editor.locator('[name="status"]'), "processing")
        editor.locator('button[type="submit"]').click()
        expect(page.locator(".record-detail .status-processing")).to_be_visible()

        page.goto(self.live_server_url + reverse("management_settings") + "?tab=brand")
        page.locator("[data-content-image] .media-picker-field-actions button").first.click()
        picker = page.locator("[data-media-picker]")
        expect(picker).to_be_visible()
        expect(picker.locator(".media-picker-item").filter(has_text="Audit photo")).to_be_visible()
        assert not page.evaluate(LAYOUT)
        page.keyboard.press("Escape")
        expect(picker).to_be_hidden()
        expect(page.locator("[data-content-image] .media-picker-field-actions button").first).to_be_focused()

        page.goto(self.live_server_url + reverse("management_media"))
        page.locator(".media-summary").filter(has_text="Audit photo").click()
        page.get_by_role("link", name="Редактировать файл").click()
        dialog = page.locator("#management-record-editor")
        frame = dialog.frame_locator("iframe")
        expect(frame.locator("[name='title']")).to_have_value("Audit photo")
        for width, height in ((960, 380), (683, 420), (320, 568)):
            page.set_viewport_size({"width": width, "height": height})
            expect(dialog).to_be_in_viewport(ratio=.95)
            expect(dialog.get_by_role("button", name="Сохранить и закрыть")).to_be_in_viewport()
            expect(dialog.get_by_role("button", name="Отмена")).to_be_in_viewport()
            assert not frame.locator("body").evaluate(
                "el => el.ownerDocument.documentElement.scrollWidth > el.ownerDocument.documentElement.clientWidth + 2"
            )
        dialog.get_by_role("button", name="Отмена").click()
        expect(dialog).not_to_be_visible()

        page.goto(self.live_server_url + reverse("management_order_detail", args=[self.order.pk]))
        status = page.locator('select[name="status"]')
        self.choose_status(status, "processing")
        status.locator("xpath=ancestor::form").locator('button[type="submit"]').click()
        expect(status).to_have_value("processing")

    def django_admin_actions(self, page):
        page.set_viewport_size({"width": 320, "height": 568})
        page.goto(self.live_server_url + self.native_value_url)
        widget = page.locator(".field-product .select2-selection")
        widget.click()
        search = page.locator(".select2-search__field:visible")
        search.fill("AUD-01")
        result = page.locator(".select2-results__option").filter(has_text=self.product.name)
        expect(result).to_be_visible()
        assert not page.evaluate(LAYOUT), page.evaluate(LAYOUT)
        page.keyboard.press("Escape")
        expect(search).to_be_hidden()

    def test_desktop_drawers(self):
        products = [Product.objects.create(
            category=self.category, name=f"Audit Box {number:02}", price=125,
            stock_quantity=100, status=Product.STATUS_PUBLISHED,
        ) for number in range(24)]
        CartItem.objects.bulk_create([CartItem(user=self.customer, product=product) for product in products])
        FavoriteItem.objects.bulk_create([FavoriteItem(user=self.customer, product=product) for product in products])
        for _ in range(12):
            Order.objects.create(user=self.customer, email=self.customer.email, total=250)
        self.client.force_login(self.customer)
        catalog = self.live_server_url + reverse("catalog") + "?sort=name_desc"

        with sync_playwright() as playwright:
            engine = os.environ.get("PAKLINE_AUDIT_ENGINES", "chromium").split(",")[0]
            browser = getattr(playwright, engine).launch()
            context = browser.new_context(viewport={"width": 1024, "height": 800}, reduced_motion="reduce")
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                "url": self.live_server_url,
            }])
            page = context.new_page()
            page.set_default_timeout(6500)
            page.goto(catalog)
            header = page.locator(".site-header")
            cart = page.locator(".cart-drawer")
            favorites = page.locator(".favorites-drawer")
            card = page.locator(f'.catalog-card[data-product-id="{self.product.pk}"]')
            header.locator(".js-cart-open").click()

            for width in (1024, 1280, 1440, 1920, 2560):
                page.set_viewport_size({"width": width, "height": 800})
                for panel, trigger in ((cart, ".js-cart-open"), (favorites, ".js-favorites-open")):
                    header.locator(trigger).click()
                    expect(panel).to_have_attribute("aria-hidden", "false")
                    expect(panel.get_by_role("dialog")).to_have_attribute("aria-modal", "false")
                    assert page.evaluate("document.querySelectorAll('.side-drawer.is-open, .cart-drawer.is-open').length") == 1
                    assert page.locator(".catalog-layout").bounding_box()["width"] <= panel.bounding_box()["x"] + 1
                    assert not (overflow := page.evaluate(LAYOUT)), (width, trigger, overflow)
            page.set_viewport_size({"width": 1440, "height": 800})
            header.locator(".js-cart-open").click()
            expect(cart).to_have_attribute("aria-hidden", "false")
            expect(page.locator("body")).not_to_have_class(re.compile("overlay-active|overlay-scroll-locked"))

            # A wheel event over a product gallery scrolls the page while a panel is docked.
            card.locator(".catalog-card-image").hover()
            start = page.evaluate("window.scrollY")
            cart_top = cart.bounding_box()["y"]
            page.mouse.wheel(0, 510)
            page.wait_for_function("(start) => window.scrollY > start", arg=start)
            assert abs(cart.bounding_box()["y"] - cart_top) < 1
            offset = page.evaluate("window.scrollY")
            page.mouse.wheel(0, -220)
            page.wait_for_function("(offset) => window.scrollY < offset", arg=offset)
            for panel, trigger, scroll_area in (
                (cart, ".js-cart-open", ".cart-items"),
                (favorites, ".js-favorites-open", ".favorite-items"),
            ):
                header.locator(trigger).click()
                area = panel.locator(scroll_area)
                area.hover()
                offset = page.evaluate("window.scrollY")
                page.mouse.wheel(0, 440)
                page.wait_for_function("(selector) => document.querySelector(selector).scrollTop > 0", arg=scroll_area)
                assert page.evaluate("window.scrollY") == offset
                expect(panel.get_by_role("button", name="Закрыть", exact=True)).to_be_in_viewport()

            favorites.locator(".store-panel-switcher .js-cart-open").click()
            card.locator(".add-to-cart").click()
            row = cart.locator(f'.cart-item[data-product-id="{self.product.pk}"]')
            expect(row).to_be_attached()
            row.locator(".quantity-plus").click()
            expect(row.locator(".cart-quantity span")).to_have_text("3")
            row.locator(".cart-remove").click()
            expect(row).to_have_count(0)
            expect(cart).to_have_attribute("aria-hidden", "false")

            cart.locator(".store-panel-switcher .js-favorites-open").click()
            card.locator(".favorite-button").click()
            favorite = favorites.locator(f'.favorite-item[data-product-id="{self.product.pk}"]')
            expect(favorite).to_be_attached()
            favorite.locator(".favorite-remove").click()
            expect(favorite).to_have_count(0)
            favorites.locator(".store-panel-switcher .account-link-control").click()
            expect(page.locator(".account-page")).to_be_visible()
            page.goto(catalog)
            header.locator(".js-favorites-open").click()

            category = page.locator(f'.catalog-sidebar a[href*="category={self.category.slug}"]').first
            category.click()
            page.wait_for_url(re.compile(rf"[?&]category={self.category.slug}(?:&|$)"))
            expect(favorites).to_have_attribute("aria-hidden", "false")
            page.locator(".catalog-toolbar-row .catalog-filter-open").click()
            filters = page.locator("#catalog-mobile-filter-panel")
            expect(filters).to_have_attribute("aria-hidden", "false")
            expect(page.locator("body")).to_have_class(re.compile("overlay-scroll-locked"))
            filters.locator('[name="price_min"]').fill("120")
            filters.locator('button[type="submit"]').click()
            page.wait_for_url(re.compile(r"[?&]price_min=120(?:&|$)"))
            expect(favorites).to_have_attribute("aria-hidden", "false")
            search = page.locator('.catalog-search-desktop input[name="q"]')
            search.fill("Audit Box")
            search.press("Enter")
            page.wait_for_url(re.compile(r"[?&]q=Audit(?:\+|%20)Box(?:&|$)"))
            expect(favorites).to_have_attribute("aria-hidden", "false")

            page.evaluate("window.scrollTo(0, 420)")
            offset = page.evaluate("window.scrollY")
            assert offset > 0
            favorites.locator(".drawer-close").click()
            expect(favorites).to_have_attribute("aria-hidden", "true")
            assert abs(page.evaluate("window.scrollY") - offset) <= 1
            assert not page.evaluate(LAYOUT)
            browser.close()

    def test_cart_cards(self):
        self.product.sku = "SKU-" + "0123456789" * 7
        self.product.old_price = 175
        self.product.quantity_step = 3
        self.product.save(update_fields=["sku", "old_price", "quantity_step"])
        self.promotion.products.add(self.product)
        bulk_customer = get_user_model().objects.create_user("bulk-buyer", "bulk@example.test")
        for number in range(9):
            product = Product.objects.create(
                category=self.category, name=f"Cart stress {number}", price="999999.99",
                status=Product.STATUS_PUBLISHED,
            )
            CartItem.objects.create(user=bulk_customer, product=product, quantity=1234567890)
        bulk_client = Client()
        bulk_client.force_login(bulk_customer)
        bulk_session = bulk_client.cookies[settings.SESSION_COOKIE_NAME].value
        self.client.force_login(self.customer)
        engine = os.environ.get("PAKLINE_AUDIT_ENGINES", "chromium").split(",")[0]
        catalog_url = self.live_server_url + reverse("catalog")

        with sync_playwright() as playwright:
            browser = getattr(playwright, engine).launch()
            context = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, reduced_motion="reduce")
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                "url": self.live_server_url,
            }])
            page = context.new_page()
            page.goto(catalog_url)
            cart = page.locator(".cart-drawer")
            nav = page.locator(".mobile-actions")
            card = page.locator(f'.catalog-card[data-product-id="{self.product.pk}"]')
            row = cart.locator(f'.cart-item[data-product-id="{self.product.pk}"]')
            nav.locator(".js-cart-open").click()
            expect(cart.locator(".cart-empty-state a")).to_be_visible()
            expect(cart.locator(".cart-panel-footer")).to_be_hidden()
            cart.locator(".cart-close").click()
            expect(card.locator(".price")).to_contain_text("125.00")
            card.locator(".add-to-cart").click()
            expect(card.locator(".add-to-cart")).to_have_text("В корзине")
            card.locator(".favorite-button").click()
            nav.locator(".js-favorites-open").click()
            favorite = page.locator(f'.favorite-item[data-product-id="{self.product.pk}"]')
            expect(favorite.locator("[data-drawer-price]")).to_contain_text("125.00")
            nav.locator(".js-cart-open").click()
            expect(row.locator("[data-drawer-old-price]")).to_contain_text("175.00")
            expect(row.locator("[data-drawer-price]")).to_contain_text("125.00")
            expect(row.locator("[data-drawer-variant]")).to_contain_text(self.group.name)
            expect(row.locator("[data-drawer-specs]")).to_contain_text("Cardboard")
            expect(row.locator(".quantity-minus")).to_be_disabled()
            page.route("**/cart/update/", lambda route: route.abort(), times=1)
            row.locator(".quantity-plus").click()
            expect(page.locator('.store-feedback[data-error="true"]')).to_be_visible()
            expect(row.locator(".cart-quantity span")).to_have_text("2")
            increase = row.locator(".quantity-plus")
            pending = []

            def inspect_pending_update(route):
                pending.append(increase.evaluate('(button) => [button.getAttribute("aria-busy"), button.disabled]'))
                route.continue_()

            page.route("**/cart/update/", inspect_pending_update, times=1)
            with page.expect_response(lambda response: response.url.endswith("/cart/update/")) as update:
                increase.click()
            assert update.value.ok
            assert pending == [["true", True]]
            expect(row.locator(".cart-quantity span")).to_have_text("5")
            expect(row.locator(".cart-line-total")).to_contain_text("625.00")
            expect(cart.locator("[data-cart-discount] strong")).to_contain_text("250.00")
            expect(cart.locator("[data-cart-summary-count]")).to_have_text("1")
            expect(row.locator(".cart-quantity span")).to_have_text("5")
            for width in (320, 360, 375, 390, 393, 414, 430, 768):
                page.set_viewport_size({"width": width, "height": 844})
                expect(cart.locator(".cart-checkout")).to_be_in_viewport()
                assert not (overflow := page.evaluate(LAYOUT)), (width, overflow)
                assert row.locator("h3").bounding_box()["width"] >= 100
                if width < 720:
                    expect(nav).to_be_visible()
                    page.wait_for_function("""() =>
                        document.querySelector('.cart-drawer').getBoundingClientRect().bottom <=
                        document.querySelector('.mobile-actions').getBoundingClientRect().top + 1""")
                    if width in (320, 393):
                        self.capture(page, f"cart-after-{width}")
            page.set_viewport_size({"width": 393, "height": 844})
            cart.locator(".cart-checkout").click()
            expect(page.locator("[data-checkout-total]")).to_contain_text("625.00")
            page.locator(".checkout-close").click()
            expect(cart).to_have_attribute("aria-hidden", "false")
            row.locator(".cart-remove").click()
            expect(cart.locator(".cart-empty-state")).to_be_visible()
            expect(cart.locator(".cart-panel-footer")).to_be_hidden()
            nav.locator(".account-link-control").click()
            expect(page.locator(".account-page")).to_be_visible()
            nav.locator(".js-favorites-open").click()
            expect(favorite).to_be_visible()

            page.goto(self.live_server_url + reverse("product_detail", args=[self.product.slug]))
            expect(page.locator("[data-detail-price]")).to_contain_text("125.00")
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": bulk_session,
                "url": self.live_server_url,
            }])
            page.goto(catalog_url)
            nav.locator(".js-cart-open").click()
            items = cart.locator(".cart-items")
            expect(items.locator(".cart-item")).to_have_count(9)
            expect(items.locator("img").first).to_have_attribute("src", re.compile("no-photo"))
            expect(items.locator(".cart-quantity span").first).to_have_text("1234567890")
            expect(items.locator(".cart-line-total").first).to_have_text("1 234 567 877 654 321.10 ₽")
            page.set_viewport_size({"width": 320, "height": 568})
            items.evaluate("(list) => { list.scrollTop = list.scrollHeight; }")
            expect(items.locator(".cart-item").last.locator(".cart-min-quantity")).to_be_in_viewport()
            expect(cart.locator(".cart-checkout")).to_be_in_viewport()
            assert not page.evaluate(LAYOUT)
            self.capture(page, "cart-after-long-list")
            browser.close()

    def test_chromium_browser_zoom(self):
        if "chromium" not in os.environ.get("PAKLINE_AUDIT_ENGINES", "chromium").split(","):
            self.skipTest("Browser zoom is exercised through a Chromium extension")
        self.client.force_login(self.staff)
        with TemporaryDirectory() as directory, sync_playwright() as playwright:
            extension = Path(directory) / "zoom"
            extension.mkdir()
            (extension / "manifest.json").write_text(json.dumps({
                "manifest_version": 3, "name": "Local zoom audit", "version": "1.0",
                "permissions": ["tabs"], "background": {"service_worker": "worker.js"},
            }), encoding="utf-8")
            (extension / "worker.js").write_text("chrome.runtime.onInstalled.addListener(() => {});", encoding="utf-8")
            context = playwright.chromium.launch_persistent_context(
                str(Path(directory) / "profile"), channel="chromium", no_viewport=True,
                args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}", "--window-size=1366,850"],
            )
            try:
                worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
                page = context.pages[0]
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": self.live_server_url,
                }])
                for path, target in (
                    (reverse("home"), ".hero .primary-cta"),
                    (reverse("catalog"), ".catalog-card .add-to-cart"),
                    (reverse("management_products"), ".catalog-management"),
                    (reverse("management_settings"), "button[type='submit'].primary-button"),
                ):
                    page.goto(self.live_server_url + path)
                    base_width = None
                    for zoom in (1, 1.25, 1.5, 2):
                        confirmed = worker.evaluate("""async ({url, zoom}) => {
                          const [tab] = await chrome.tabs.query({url});
                          await chrome.tabs.setZoom(tab.id, zoom);
                          return chrome.tabs.getZoom(tab.id);
                        }""", {"url": page.url, "zoom": zoom})
                        self.assertAlmostEqual(confirmed, zoom, places=2)
                        if zoom == 1:
                            base_width = page.evaluate("innerWidth")
                        else:
                            page.wait_for_function(
                                "([width, zoom]) => Math.abs(innerWidth * zoom - width) < 4",
                                arg=[base_width, zoom],
                            )
                        self.assertFalse(page.evaluate(LAYOUT), (path, zoom, page.evaluate(LAYOUT)))
                        expect(page.locator(target).first).to_be_visible()
            finally:
                context.close()

    def test_browser_routes(self):
        failures = []
        self.client.force_login(self.staff)
        self.admin_request = self.client.get(reverse("management_dashboard")).wsgi_request
        self.native_value_url = reverse("admin:store_productattribute_change", args=[self.product.attributes.get().pk])
        public = self.public_routes()
        cms = self.cms_routes()
        native = self.django_admin_routes()
        favorite_client = Client()
        favorite_client.force_login(get_user_model().objects.create_user("favorite-audit"))
        favorite_session = favorite_client.cookies[settings.SESSION_COOKIE_NAME].value
        for engine in os.environ.get("PAKLINE_AUDIT_ENGINES", "chromium").split(","):
            with sync_playwright() as playwright:
                browser = getattr(playwright, engine).launch()
                theme = os.environ.get("PAKLINE_AUDIT_THEME", "dark")
                context = browser.new_context(color_scheme=theme, reduced_motion="reduce", has_touch=True)
                page = context.new_page()
                page.set_default_timeout(6500)
                errors = []
                page.on("pageerror", lambda error: errors.append((page.url, str(error))))
                if os.environ.get("PAKLINE_AUDIT_ROUTES", "1") == "1":
                    self.audit(page, public, failures)
                if os.environ.get("PAKLINE_AUDIT_ACTIONS", "1") == "1":
                    for scenario in (self.check_navigation, self.public_actions, self.favorite_navigation):
                        try:
                            if scenario == self.favorite_navigation:
                                context.add_cookies([{
                                    "name": settings.SESSION_COOKIE_NAME,
                                    "value": favorite_session,
                                    "url": self.live_server_url,
                                }])
                            scenario(page)
                        except (AssertionError, BrowserError):
                            failures.append((engine, scenario.__name__, traceback.format_exc()))
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME, "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": self.live_server_url,
                }])
                if os.environ.get("PAKLINE_AUDIT_ROUTES", "1") == "1":
                    self.audit(page, cms, failures)
                if os.environ.get("PAKLINE_AUDIT_ACTIONS", "1") == "1":
                    for scenario in (self.cms_actions, self.category_and_promotions):
                        try:
                            scenario(page)
                        except (AssertionError, BrowserError):
                            failures.append((engine, scenario.__name__, traceback.format_exc()))
                if os.environ.get("PAKLINE_AUDIT_NATIVE", "1") == "1" and os.environ.get("PAKLINE_AUDIT_ROUTES", "1") == "1":
                    self.audit(page, native, failures)
                if os.environ.get("PAKLINE_AUDIT_NATIVE", "1") == "1" and os.environ.get("PAKLINE_AUDIT_ACTIONS", "1") == "1":
                    try:
                        self.django_admin_actions(page)
                    except (AssertionError, BrowserError) as error:
                        failures.append((engine, "Django admin interactions", str(error)))
                print(f"{engine}/{theme}: {len(public)} public/login, {len(cms)} CMS, {len(native)} Django admin routes enumerated", flush=True)
                for error in errors:
                    failures.append((engine, "JavaScript", error))
                browser.close()
        for failure in failures:
            print(repr(failure), flush=True)
        if failures:
            self.fail(f"{len(failures)} route/layout/JavaScript failures")


if __name__ == "__main__":
    labels = [f"__main__.{label}" for label in sys.argv[1:]] or ["__main__"]
    raise SystemExit(bool(DiscoverRunner(debug_mode=True, interactive=False).run_tests(labels)))
