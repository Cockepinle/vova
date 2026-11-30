"""Run with py -3.12 tests/product_catalog_browser.py and Playwright Chromium."""
from io import BytesIO
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import django
from django.conf import settings

scratch = TemporaryDirectory()
os.environ.update(
    DJANGO_SETTINGS_MODULE="vova.settings", DJANGO_SKIP_DOTENV="1", DATABASE_URL="",
    DEBUG="1", SECRET_KEY="product-catalog-browser-test", VERCEL="", CLOUDINARY_URL="",
    MEDIA_ROOT=scratch.name, ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
)
django.setup()
assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test.runner import DiscoverRunner
from django.urls import reverse
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from store.models import AttributeDefinition, Category, Order, OrderItem, Product, Promotion, VariantGroup


class ProductCatalogBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user("browser-catalog", is_staff=True)
        self.client.force_login(self.staff)
        self.parent = Category.objects.create(name="Упаковка")
        self.paper = Category.objects.create(name="Бумажные изделия", parent=self.parent)
        self.other = Category.objects.create(name="Салфетки")
        for i in range(85):
            Product.objects.create(category=self.paper, name=f"Пакет {i:03}", price=10, sku=f"CAT-{i:05}",
                                   status=Product.STATUS_PUBLISHED)
        self.product = Product.objects.get(name="Пакет 021")
        self.alternative = Product.objects.get(name="Пакет 022")
        self.field = AttributeDefinition.objects.create(name="Рисунок", value_type="text")
        self.product.attributes.create(attribute=self.field, value_text="Старый")
        self.promotion = Promotion.objects.create(title="Тестовая акция")
        self.group = VariantGroup.objects.create(name="Размеры упаковки")

    def test_quick_delete_confirmation_and_protected_order(self):
        Product.objects.filter(sku__in=[f"CAT-{i:05}" for i in range(81, 85)]).delete()
        order = Order.objects.create(user=self.staff)
        OrderItem.objects.create(order=order, product=self.product, product_name=self.product.name,
                                 quantity=1, price=10, line_total=10)
        filters = {"category": self.paper.pk, "per_page": 10, "q": "Пакет", "status": "published"}
        url = self.live_server_url + reverse("management_products") + "?" + urlencode(filters)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 390, "height": 850}, color_scheme="dark")
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            native_dialogs = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("dialog", lambda dialog: (native_dialogs.append(dialog.type), dialog.dismiss()))
            page.goto(url + "&page=3")
            protected = page.locator(f'[data-product-row="{self.product.pk}"]')
            checkbox = protected.locator('[name="ids"]')
            checkbox.check()
            dialog = page.locator("[data-action-confirmation]")
            button = protected.get_by_role("button", name="Удалить товар")
            button.click()
            expect(dialog).to_contain_text(self.product.name)
            dialog.get_by_role("button", name="Отмена").click()
            expect(protected).to_be_visible()
            button.click()
            dialog.get_by_role("button", name="Удалить", exact=True).click()
            expect(page.locator(".workspace-notice")).to_contain_text("связан с заказами")
            expect(checkbox).to_be_checked()

            page.goto(url + "&page=9")
            page.evaluate("window.deleteMarker = true")
            target = page.locator('[data-product-row]').last
            expect(target).to_contain_text("Пакет 080")
            target.get_by_role("button", name="Удалить товар").click()
            dialog.get_by_role("button", name="Удалить", exact=True).click()
            expect(page.locator("[data-catalog-pagination]")).to_contain_text("Страница 8 из 8")
            expect(page.locator(".catalog-category-link[aria-current] span").last).to_have_text("80")
            expect(page.get_by_text("Пакет 080", exact=True)).to_have_count(0)
            self.assertEqual(page.url, url + "&page=8")
            self.assertTrue(page.evaluate("window.deleteMarker"))
            self.assertEqual(native_dialogs, [])
            self.assertEqual(errors, [])
            browser.close()
        self.assertTrue(OrderItem.objects.filter(order=order, product=self.product).exists())
        self.assertFalse(Product.objects.filter(sku="CAT-00080").exists())

    def test_catalog_workflow_at_mobile_and_desktop_widths(self):
        filters = urlencode({"category": self.paper.pk, "per_page": 25, "page": 1,
                             "q": "Пакет", "status": "published", "sort": "name"})
        url = self.live_server_url + reverse("management_products") + "?" + filters
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            table = page.locator(".catalog-table-wrap")
            row = page.locator(f'[data-product-row="{self.product.pk}"]')
            edit = row.locator(".catalog-icon[data-management-editor]")
            dialog = page.locator("#catalog-editor")
            frame = page.frame_locator("[data-editor-frame]")
            form = frame.locator("[data-embedded-editor]")
            save = page.locator('[data-editor-save="stay"]')
            save_close = page.locator('[data-editor-save="close"]')
            name = form.locator('[name="name"]')
            check = row.locator('[name="ids"]')
            notice = page.locator("[data-catalog-notice]")
            branch = page.locator(f'[data-category-branch="{self.parent.pk}"]')
            tabs = frame.get_by_role("tab")

            edit.scroll_into_view_if_needed()
            check.check()
            table.evaluate("(el) => el.scrollLeft = 175")
            position = table.evaluate("(el) => [el.scrollTop, el.scrollLeft]")
            page_position = page.evaluate("[scrollX, scrollY]")
            edit.click()
            expect(name).to_have_value(self.product.name)
            name.fill("Пакет 021 после сохранения")
            tabs.get_by_text("Характеристики", exact=True).click()
            form.locator(f'[name="field_{self.field.pk}"]').fill("Новый")
            tabs.get_by_text("Акции", exact=True).click()
            form.locator(f'[name="promotions"][value="{self.promotion.pk}"]').check()
            tabs.get_by_text("Модификации товара", exact=True).click()
            form.locator("[data-open-variant]").click()
            frame.locator("[data-dialog-group]").select_option(str(self.group.pk))
            frame.locator("[data-use-variant]").click()

            # Upload a local image with the existing gallery and media picker.
            tabs.get_by_text("Фотографии", exact=True).click()
            form.locator("[data-gallery-pick]").click()
            image = BytesIO()
            Image.new("RGB", (256, 256), "beige").save(image, format="PNG")
            frame.locator("[data-media-picker-upload]").set_input_files({
                "name": "catalog.png", "mimeType": "image/png", "buffer": image.getvalue(),
            })
            expect(frame.locator("[data-media-picker-pending]")).to_be_visible()
            frame.locator("[data-media-picker-send]").click()
            expect(frame.locator("[data-media-picker-status]")).to_have_text("Файлы загружены и отмечены для выбора.")
            frame.locator("[data-media-picker-apply]").click()
            form.locator("[data-gallery-alt]").fill("Фото пакета")
            save.click()
            expect(page.locator("[data-editor-status]")).to_have_text("Товар сохранён.")
            expect(dialog).to_be_visible()
            expect(row.locator(".catalog-product-name")).to_have_text("Пакет 021 после сохранения")
            expect(check).to_be_checked()
            expect(form.locator("[data-gallery-alt]")).to_have_value("Фото пакета")
            expect(tabs.get_by_text("Фотографии", exact=True)).to_have_attribute("aria-selected", "true")
            form.evaluate("(element) => { element.noValidate = true; }")
            tabs.get_by_text("Основная информация", exact=True).click()
            name.fill("")
            tabs.get_by_text("Фотографии", exact=True).click()
            save_close.click()
            expect(form.locator(".errorlist").first).to_be_visible()
            expect(dialog).to_be_visible()
            name.fill("Пакет 021 окончательно")
            save_close.click()
            expect(dialog).not_to_be_visible()
            expect(notice).to_have_text("Товар сохранён.")
            self.assertEqual(table.evaluate("(el) => [el.scrollTop, el.scrollLeft]"), position)
            self.assertEqual(page.evaluate("[scrollX, scrollY]"), page_position)
            expect(page).to_have_url(url)
            expect(check).to_be_checked()
            expect(branch).to_have_attribute("open", "")

            row.locator(".catalog-product-name").click()
            expect(name).to_have_value("Пакет 021 окончательно")
            name.fill("Пакет несохранённый")
            prompts = []
            def dismiss(prompt):
                prompts.append(prompt.message)
                prompt.dismiss()
            page.once("dialog", dismiss)
            name.press("Escape")
            expect(dialog).to_be_visible()
            self.assertIn("Закрыть без сохранения", prompts[0])
            page.once("dialog", lambda prompt: prompt.accept())
            page.locator("[data-editor-close]").last.click()
            expect(dialog).not_to_be_visible()
            row.locator(".catalog-product-name").click()
            expect(name).to_have_value("Пакет 021 окончательно")
            tabs.get_by_text("Категории", exact=True).click()
            form.locator('[name="category"]').select_option(str(self.other.pk))
            save_close.click()
            expect(row).to_have_count(0)
            expect(dialog).not_to_be_visible()
            expect(page.locator(f'.catalog-category-link[href*="category={self.other.pk}"] span').last).to_have_text("1")
            expect(page.locator('.catalog-category-link[aria-current] span').last).to_have_text("84")

            alt = page.locator(f'[data-product-row="{self.alternative.pk}"]')
            alt.locator("[data-catalog-publish]").click()
            expect(alt).to_have_count(0)
            expect(notice).to_have_text("Товар снят с публикации.")
            page.locator(".catalog-filters summary").click()
            page.locator('.catalog-filter-fields .cms-select-trigger').first.click()
            page.get_by_role("option", name="Все статусы", exact=True).click()
            page.get_by_role("button", name="Применить").click()
            alt.locator("[data-catalog-publish]").click()
            expect(alt.locator("[data-catalog-publish]")).to_have_attribute("data-published", "published")

            page.get_by_role("link", name="+ Добавить товар").click()
            name.fill("Пакет 000 новый")
            tabs.get_by_text("Категории", exact=True).click()
            form.locator('[name="category"]').select_option(str(self.paper.pk))
            save_close.click()
            expect(tabs.get_by_text("Цены", exact=True)).to_have_attribute("aria-selected", "true")
            form.locator('[name="price"]').fill("21.50")
            save_close.click()
            expect(dialog).not_to_be_visible()
            expect(page.get_by_role("link", name="Пакет 000 новый")).to_be_visible()
            expect(page.locator('.catalog-category-link[aria-current] span').last).to_have_text("85")

            for width in (320, 375, 390, 430, 768, 1440):
                with self.subTest(width=width):
                    page.set_viewport_size({"width": width, "height": 800})
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                    if width == 320:
                        expect(page.locator("#catalog-categories")).to_be_hidden()
                        page.locator("[data-catalog-categories]").click()
                        expect(page.locator("#catalog-categories")).to_be_visible()
                        page.locator("[data-catalog-categories]").click()
                    alt.locator(".catalog-product-name").click()
                    expect(name).to_have_value(self.alternative.name)
                    expect(save_close).to_be_in_viewport()
                    bounds = dialog.bounding_box()
                    self.assertLessEqual(bounds["x"] + bounds["width"], width)
                    self.assertTrue(form.evaluate("(el) => el.ownerDocument.documentElement.scrollWidth <= el.ownerDocument.documentElement.clientWidth"))
                    page.locator("[data-editor-expand]").click()
                    expect(page.locator("[data-editor-expand]")).to_have_attribute("aria-pressed", "true")
                    page.locator("[data-editor-expand]").click()
                    name.press("Escape")
                    expect(dialog).not_to_be_visible()
            self.assertEqual(errors, [])
            browser.close()

        self.product.refresh_from_db()
        self.assertEqual(self.product.variant_group_id, self.group.pk)
        self.assertEqual(self.product.attributes.get().value_text, "Новый")
        self.assertTrue(self.promotion.products.filter(pk=self.product.pk).exists())


if __name__ == "__main__":
    raise SystemExit(bool(DiscoverRunner(interactive=False).run_tests(["__main__"])))
