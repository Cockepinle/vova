"""Run with py tests/storefront_followup_browser.py and Playwright Chromium."""
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import django
from django.conf import settings

os.environ.update(
    DJANGO_SETTINGS_MODULE="vova.settings", DJANGO_SKIP_DOTENV="1", DATABASE_URL="",
    DEBUG="1", SECRET_KEY="storefront-followup-browser", VERCEL="", CLOUDINARY_URL="",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
)
django.setup()
assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"

from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.test.runner import DiscoverRunner
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from store.models import CartItem, Category, DeliveryMethod, Order, PageContent, PaymentMethod, Product, VariantGroup
from store.test_media_uploads import image_file


media_directory = TemporaryDirectory()


@override_settings(MEDIA_ROOT=media_directory.name)
class StorefrontFollowupBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.home = reverse("home")
        blocks = [{
            "id": "cart-drawer", "type": "html",
            "content": {"html": '<div id="account-drawer" class="js-cart-open">' + "W" * 800 + '</div>'},
            "styles": {"width": "8000px", "margin": "-900px"}, "style_css": "position:fixed;inset:0",
        }, {
            "type": "text", "content": {"text": "Информация для широкого экрана"},
            "responsive": {"hidden_mobile": True},
        }]
        PageContent.objects.update_or_create(page="home", defaults={
            "h1": "Универсальный магазин", "hero_label": "Всё для вас и вашего бизнеса",
            "subtitle": "Более 1000 наименований", "is_visible": True,
            "published_design": {"append_to_page": False}, "published_structure": blocks,
        })
        PageContent.objects.filter(page="catalog").update(published_structure=blocks)
        self.categories = [
            Category.objects.create(name=f"Оптовая категория {index:02}", sort_order=index)
            for index in range(18)
        ]
        self.products = [
            Product.objects.create(name=f"Оптовый товар {index}", category=self.categories[0],
                                   price=3, status=Product.STATUS_PUBLISHED)
            for index in range(4)
        ]

    def test_responsive_hero_and_category_navigation(self):
        email = "builder-browser@example.test"
        get_user_model().objects.create_user(email, email=email, password="browser-login-password")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            desktop = browser.new_page()
            errors = []
            desktop.on("pageerror", lambda error: errors.append(str(error)))
            desktop.goto(self.live_server_url + self.home)
            slot = desktop.locator('[data-content-slot="supplemental"]')
            expect(slot).to_be_visible()
            expect(desktop.locator("#account-drawer")).to_have_count(1)
            expect(desktop.locator("#cart-drawer")).to_have_count(1)
            self.assertFalse(slot.locator("[id], .js-cart-open").count())
            self.assertTrue(slot.evaluate("el => el.previousElementSibling.tagName === 'MAIN'"))
            hero = desktop.locator(".hero")
            carousel = desktop.locator("[data-quick-categories]")
            self.assertTrue(carousel.evaluate("el => el.parentElement.id === 'catalog' && el.nextElementSibling.matches('.category-grid')"))
            link = carousel.get_by_role("link").first
            expect(link).to_have_text(self.categories[0].name)
            for width, height in ((1280, 720), (1366, 768), (1440, 900), (1920, 1080), (820, 1180), (390, 844)):
                with self.subTest(width=width, height=height):
                    desktop.set_viewport_size({"width": width, "height": height})
                    self.assertLessEqual(desktop.evaluate("document.documentElement.scrollWidth"), width)
                    desktop_copy = slot.get_by_text("Информация для широкого экрана")
                    if width < 768:
                        expect(desktop_copy).to_be_hidden()
                    else:
                        expect(desktop_copy).to_be_visible()
                    self.assertTrue(hero.evaluate("el => el.scrollHeight <= el.clientHeight + 1"))
                    self.assertTrue(hero.get_by_role("link", name="Смотреть каталог").is_visible())
                    if width >= 1280:
                        measured = hero.bounding_box()["height"]
                        self.assertGreaterEqual(measured, 320)
                        self.assertLessEqual(measured, 380)
            desktop.set_viewport_size({"width": 1366, "height": 768})
            desktop.locator(".site-header .js-account-open").click()
            login = desktop.locator(".account-form-login")
            login.locator('[name="email"]').fill(email)
            login.locator('[name="password"]').fill("browser-login-password")
            with desktop.expect_response(lambda response: response.url.endswith("/account/login/")) as auth:
                login.get_by_role("button", name="Войти").click()
            self.assertTrue(auth.value.ok)
            desktop.wait_for_function("window.isAuthenticated")
            carousel.get_by_role("button", name="Следующие категории").click()
            desktop.wait_for_function("document.querySelector('.quick-category-list').scrollLeft > 50")
            carousel.get_by_role("button", name="Предыдущие категории").click()
            desktop.wait_for_function("document.querySelector('.quick-category-list').scrollLeft < 2")
            link.click()
            self.assertIn(f"category={self.categories[0].slug}", desktop.url)
            expect(desktop.get_by_role("heading", name=self.categories[0].name)).to_be_visible()

            mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                      color_scheme="dark")
            mobile.on("pageerror", lambda error: errors.append(str(error)))
            mobile.goto(self.live_server_url + self.home)
            expect(mobile.get_by_role("button", name="Следующие категории")).to_be_hidden()
            strip = mobile.locator(".quick-category-list")
            strip.scroll_into_view_if_needed()
            bounds = strip.bounding_box()
            cdp = mobile.context.new_cdp_session(mobile)
            x, y = bounds["x"] + bounds["width"] - 30, bounds["y"] + bounds["height"] / 2
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
            for offset in (30, 60, 110, 150, 195):
                cdp.send("Input.dispatchTouchEvent", {
                    "type": "touchMove", "touchPoints": [{"x": x - offset, "y": y}],
                })
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            mobile.wait_for_function("document.querySelector('.quick-category-list').scrollLeft > 50")
            self.assertLessEqual(mobile.evaluate("document.documentElement.scrollWidth"), 390)
            self.assertEqual(errors, [])
            browser.close()

    def test_legacy_images_variant_selection_and_cart_button_on_desktop_and_mobile(self):
        category = self.categories[0]
        category.image = "media/" + default_storage.save("categories/original.png", image_file("original.png"))
        category.save(update_fields=["image"])
        group = VariantGroup.objects.create(name="Тестовая группа")
        original, alternative = self.products[:2]
        original.image = "media/" + default_storage.save("products/original.png", image_file("original.png"))
        original.variant_group = group
        original.save(update_fields=["image", "variant_group"])
        alternative.variant_group = group
        alternative.save(update_fields=["variant_group"])

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in (320, 390, 768, 1366):
                with self.subTest(width=width):
                    page = browser.new_page(viewport={"width": width, "height": 844}, has_touch=width < 720)
                    page.goto(self.live_server_url + self.home)
                    category_thumbnail = page.locator("#catalog .quick-category-list img").first
                    category_thumbnail.scroll_into_view_if_needed()
                    expect(category_thumbnail).to_have_attribute("src", "/media/categories/original.png")
                    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=category_thumbnail.element_handle())
                    category_card = page.locator("#catalog .category-grid img").first
                    category_card.scroll_into_view_if_needed()
                    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=category_card.element_handle())
                    page.goto(self.live_server_url + reverse("product_detail", args=[original.slug]))
                    photo = page.locator("[data-detail-main-image]")
                    expect(photo).to_have_attribute("src", "/media/products/original.png")
                    page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=photo.element_handle())
                    page.locator(".product-detail-variants summary").click()
                    page.evaluate('window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: false}))')
                    page.get_by_role("link", name=f"Вариант товара: {alternative.name}").click()
                    expect(page.get_by_role("heading", name=alternative.name, exact=True)).to_be_visible()
                    opener = page.locator(".mobile-actions .js-cart-open" if width <= 720 else ".site-header .js-cart-open")
                    opener.click()
                    catalog = page.locator("#cart-drawer .cart-catalog-link")
                    expect(catalog).to_be_visible()
                    self.assertGreaterEqual(catalog.bounding_box()["height"], 44)
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                    catalog.click()
                    expect(page).to_have_url(self.live_server_url + reverse("catalog"))
                    page.close()
            browser.close()

    def test_catalog_headings_replace_breadcrumbs_in_both_themes(self):
        PageContent.objects.update_or_create(page="catalog", defaults={"h1": "Все товары", "is_visible": True})
        catalog = reverse("catalog")
        categories = reverse("catalog_categories")
        category = self.categories[0]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for theme in ("light", "dark"):
                for width in (390, 1366):
                    with self.subTest(theme=theme, width=width):
                        page = browser.new_page(viewport={"width": width, "height": 844}, color_scheme=theme)
                        page.goto(self.live_server_url + categories, wait_until="domcontentloaded")
                        expect(page.locator("html")).to_have_attribute("data-theme", theme)
                        title = page.locator(".catalog-content > .catalog-page-header:first-child h1")
                        expect(title).to_have_text("Все категории")
                        expect(page.get_by_role("navigation", name="Хлебные крошки")).to_have_count(0)
                        gap = title.evaluate("el => el.getBoundingClientRect().top - document.querySelector('.site-header').getBoundingClientRect().bottom")
                        self.assertGreaterEqual(gap, 0)
                        self.assertLessEqual(gap, 36)
                        page.locator(".catalog-all-categories").get_by_role("link", name=category.name).click()
                        expect(title).to_have_text(category.name)
                        if width > 920:
                            sidebar = page.locator(".catalog-sidebar")
                            expect(sidebar).to_be_visible()
                            sidebar.get_by_role("link", name="Все товары").click()
                            expect(page).to_have_url(self.live_server_url + catalog)
                            expect(title).to_have_text("Все товары")
                        else:
                            page.locator(".catalog-category-open").click()
                            expect(page.locator("#catalog-mobile-category-tree")).to_have_attribute("aria-hidden", "false")
                        page.goto(self.live_server_url + reverse("product_detail", args=[self.products[0].slug]),
                                  wait_until="domcontentloaded")
                        expect(page.get_by_role("link", name="Назад", exact=True)).to_be_visible()
                        expect(page.get_by_role("navigation", name="Хлебные крошки")).to_have_count(0)
                        page.close()
            browser.close()

    def test_cart_badges_update_with_real_quantity_controls(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.goto(self.live_server_url + self.home)
            for product in self.products:
                status = page.evaluate("""async id => {
                    const csrf = decodeURIComponent(document.cookie.split('; ')
                        .find(cookie => cookie.startsWith('csrftoken=')).split('=')[1]);
                    const response = await fetch('/cart/update/', {
                        method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf},
                        body: JSON.stringify({product_id: id, quantity: 15000})
                    });
                    return response.status;
                }""", product.pk)
                self.assertEqual(status, 200)
            page.reload()
            expect(page.locator("#cart-count")).to_have_text("4")
            page.locator("#cart-count").click()
            drawer = page.locator(".cart-drawer")
            expect(drawer.locator("[data-cart-summary-count]")).to_have_text("4")
            row = drawer.locator(".cart-item").first
            row.locator(".quantity-plus").click()
            expect(row.locator(".cart-quantity span")).to_have_text("15001")
            expect(page.locator("#cart-count")).to_have_text("4")
            row.locator(".cart-remove").click()
            expect(page.locator("#cart-count")).to_have_text("3")
            expect(page.locator("[data-cart-count]")).to_have_text("3")
            drawer.locator(".cart-clear").click()
            expect(page.locator("#cart-count")).to_have_text("0")
            expect(page.locator("[data-cart-count]")).to_have_text("0")
            browser.close()


    def test_category_grid_and_card_remove_without_navigation(self):
        category = self.categories[0]
        child = Category.objects.create(name="Вложенная категория", parent=category)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + self.home)
            page.locator(".hero .primary-cta").click()
            expect(page.locator("main h1")).to_have_text("Все категории")
            grid = page.locator(".catalog-all-categories")
            expect(grid.get_by_role("link")).to_have_count(19)
            for width in (1920, 1366, 820, 390):
                page.set_viewport_size({"width": width, "height": 850})
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                expect(grid).to_be_visible()
            page.locator(".catalog-category-open").click()
            tree = page.locator(".catalog-mobile-category-tree")
            expect(tree).to_be_visible()
            tree.get_by_role("button", name=f"Показать подкатегории: {category.name}").click()
            expect(tree.get_by_role("link", name=child.name)).to_be_visible()
            tree.get_by_role("link", name="Все товары").click()
            expect(page.locator(".catalog-all-categories")).to_have_count(0)
            page.set_viewport_size({"width": 1366, "height": 768})
            page.locator(".catalog-sidebar").get_by_role("link", name="Все категории").click()
            expect(grid).to_be_visible()
            grid.get_by_role("link", name=category.name).click()
            card = page.locator(f'.catalog-card[data-product-id="{self.products[0].pk}"]')
            expect(card).to_be_visible()
            card.locator(".quantity-input").fill("15000")
            card.get_by_role("button", name="В корзину").click()
            expect(page.locator("#cart-count")).to_have_text("1")
            expect(card.get_by_role("button", name="В корзине")).to_be_visible()
            remove = card.get_by_role("button", name="Удалить из корзины")
            expect(remove).to_be_visible()
            before = page.url
            remove.click()
            expect(page.locator("#cart-count")).to_have_text("0")
            expect(card.get_by_role("button", name="В корзину")).to_be_visible()
            expect(remove).to_be_hidden()
            self.assertEqual(page.url, before)
            self.assertEqual(errors, [])
            browser.close()

    def test_checkout_keeps_fields_on_error_and_closes_once_on_success(self):
        PaymentMethod.objects.get_or_create(code="invoice", defaults={"name": "Получить счёт", "kind": PaymentMethod.KIND_INVOICE})
        DeliveryMethod.objects.get_or_create(code="pickup", defaults={"name": "Самовывоз", "kind": DeliveryMethod.KIND_PICKUP})
        customer = get_user_model().objects.create_user("checkout-browser", email="buyer@example.test")
        self.client.force_login(customer)
        CartItem.objects.create(user=customer, product=self.products[0], quantity=15000)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + reverse("catalog"))
            page.locator(".mobile-actions .js-cart-open").click()
            page.locator(".cart-checkout").click()
            checkout = page.locator(".checkout-drawer")
            expect(checkout).to_have_attribute("aria-hidden", "false")
            form = checkout.locator("form")
            for name, value in (("full_name", "Покупатель"), ("phone", "+79990000000"),
                                ("email", customer.email), ("comment", "Сохранить этот комментарий")):
                form.locator(f'[name="{name}"]').fill(value)
            submit = form.get_by_role("button", name="Отправить заказ")
            page.route("**/cart/checkout/", lambda route: route.fulfill(
                status=400, json={"error": "Проверьте параметры заказа"},
            ))
            submit.click()
            expect(form.locator(".checkout-message")).to_contain_text("Проверьте параметры заказа")
            expect(form.locator('[name="comment"]')).to_have_value("Сохранить этот комментарий")
            expect(checkout).to_have_attribute("aria-hidden", "false")
            page.unroute("**/cart/checkout/")
            requests = []
            page.on("request", lambda request: requests.append(request.url) if request.url.endswith("/cart/checkout/") else None)
            with page.expect_response(lambda response: response.url.endswith("/cart/checkout/")) as sent:
                submit.evaluate("button => { button.form.requestSubmit(button); button.form.requestSubmit(button); }")
            result = sent.value
            self.assertEqual(result.status, 200, result.text())
            self.assertTrue(result.json()["ok"])
            expect(checkout).to_have_attribute("aria-hidden", "true")
            expect(page.locator("body")).not_to_have_class(re.compile("overlay-scroll-locked"))
            expect(page.locator("[data-store-feedback]")).to_contain_text("принят")
            expect(page.locator("[data-cart-count]")).to_have_text("0")
            self.assertEqual(len(requests), 1)
            self.assertEqual(errors, [])
            browser.close()
        order = Order.objects.get(user=customer)
        self.assertEqual(order.items.get().quantity, 15000)


    def test_home_banner_editor_draft_preview_and_publication(self):
        staff = get_user_model().objects.create_superuser("browser-home-editor")
        self.client.force_login(staff)
        home = PageContent.objects.get(page="home")
        url = reverse("management_page_blocks", args=[home.pk])
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + url)
            page.get_by_role("link", name="Нижний баннер главной страницы").click()
            page.locator('[name="content-text"]').fill("Подберём товар для вашей задачи")
            expect(page.locator('[name="content-url"], [name="section-hidden"], [name="content-button"]')).to_have_count(0)
            editor_url = page.url
            page.locator("[data-block-preview-open]").click()
            preview = page.locator("[data-block-preview]")
            iframe = preview.frame_locator("iframe")
            banner = iframe.locator(".home-managed-banner")
            expect(banner.get_by_role("heading")).to_have_text("Подберём товар для вашей задачи")
            expect(banner.get_by_role("link", name="Запросить расчет")).to_have_attribute("href", "/contacts/#request-form")
            self.assertGreater(preview.bounding_box()["height"], 700)
            self.assertGreaterEqual(iframe.locator("body").evaluate("() => window.innerWidth"), 1024)
            for name, width in (("Планшет", 768), ("Телефон", 390)):
                device = preview.get_by_role("button", name=name)
                device.click()
                expect(device).to_have_attribute("aria-pressed", "true")
                self.assertEqual(iframe.locator("body").evaluate("() => window.innerWidth"), width)
            self.assertGreater(banner.evaluate("el => { el.scrollIntoView(); return window.scrollY; }"), 0)
            iframe.locator("body").press("Escape")
            expect(preview).to_be_hidden()
            self.assertEqual(page.url, editor_url)
            expect(page.locator('[data-page-editor] [name="content-text"]')).to_have_value("Подберём товар для вашей задачи")
            expect(page.locator("[data-block-preview-open]")).to_be_focused()
            page.get_by_role("button", name="Сохранить в черновик").click()
            page.locator("[data-block-preview-open]").click()
            expect(banner.get_by_role("heading")).to_have_text("Подберём товар для вашей задачи")
            preview.get_by_role("button", name="Закрыть предпросмотр").click()
            expect(preview).to_be_hidden()
            page.get_by_role("button", name="Опубликовать блоки").click()
            page.goto(self.live_server_url + self.home)
            expect(page.locator(".home-managed-banner h2")).to_have_text("Подберём товар для вашей задачи")
            page.locator(".home-managed-banner a").click()
            self.assertTrue(page.url.endswith("/contacts/#request-form"))
            expect(page.locator("#request-form")).to_be_visible()
            self.assertEqual(errors, [])
            browser.close()


if __name__ == "__main__":
    raise SystemExit(bool(DiscoverRunner(interactive=False).run_tests(["__main__"])))
