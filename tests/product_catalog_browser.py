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

from store.models import AttributeDefinition, Category, Order, OrderItem, PageContent, Product, Promotion, VariantGroup


class ProductCatalogBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_superuser("browser-catalog")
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

    def test_bulk_category_dialog_and_sticky_product_toolbar(self):
        destination = Category.objects.create(name="Бумажные салфетки", parent=self.other)
        catalog = self.live_server_url + reverse("management_products")
        edit = self.live_server_url + reverse("management_product_edit", args=[self.product.pk])
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 390, "height": 780}, color_scheme="dark")
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            dialogs = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("dialog", lambda dialog: (dialogs.append(dialog.type), dialog.accept()))
            page.goto(catalog + "?" + urlencode({"category": self.paper.pk, "per_page": 25}))
            for product in (self.product, self.alternative):
                page.locator(f'[data-product-row="{product.pk}"] [name="ids"]').check()
            page.get_by_role("button", name="Массовое действие:", exact=False).click()
            page.get_by_role("option", name="Изменить категорию").click()
            dialog = page.locator("[data-catalog-category-dialog]")
            expect(dialog).to_contain_text("Выбрано товаров: 2")
            expect(dialog.get_by_role("button", name="Подтвердить")).to_be_disabled()
            dialog.get_by_role("button", name="Отмена").click()
            expect(dialog).to_be_hidden()
            page.locator("[data-catalog-apply-bulk]").click()
            dialog.get_by_role("button", name="Категория назначения:", exact=False).click()
            dialog.get_by_role("option", name=f"{self.other.name} / {destination.name}", exact=True).click()
            dialog.get_by_role("button", name="Подтвердить").click()
            expect(page.locator(".workspace-notice")).to_contain_text("Изменено товаров: 2 из 2")
            expect(page.locator(f'[data-product-row="{self.product.pk}"]')).to_have_count(0)

            page.goto(edit)
            toolbar = page.locator("[data-product-toolbar]")
            save = toolbar.get_by_role("button", name="Сохранить", exact=True)
            name = page.locator('[name="name"]')
            preview = toolbar.get_by_role("link", name="Предпросмотр на сайте")
            expect(toolbar.get_by_role("heading", level=1)).to_have_text("Редактировать товар")
            self.assertTrue(save.evaluate("(button) => button.form.id === 'product-editor-form'"))
            for width in (320, 390, 1440):
                page.set_viewport_size({"width": width, "height": 780})
                page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight / 2)")
                expect(save).to_be_in_viewport()
                expect(preview).to_be_in_viewport()
                self.assertAlmostEqual(toolbar.bounding_box()["y"], 0, delta=1)
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            page.locator(".theme-toggle").click()
            expect(save).to_be_in_viewport()
            with context.expect_page() as popup_info:
                preview.click()
            popup = popup_info.value
            popup.wait_for_load_state()
            self.assertIn("?preview=1", popup.url)
            popup.close()

            name.fill("")
            save.click()
            self.assertTrue(name.evaluate("(input) => input.validity.valueMissing"))
            expect(name).to_be_focused()
            name.fill("Черновое имя")
            expect(toolbar).to_contain_text("Черновик сохранён")
            page.reload()
            expect(name).to_have_value("Черновое имя")
            expect(toolbar).to_contain_text("Черновик восстановлен")
            toolbar.get_by_role("button", name="Сбросить черновик").click()
            expect(name).to_have_value(self.product.name)
            expect(toolbar.locator(".draft-bar")).to_be_hidden()
            name.fill("Новое имя товара")
            page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight / 2)")
            save.click()
            expect(page.locator(".mgmt-messages")).to_contain_text("Товар сохранён")
            expect(toolbar.locator(".draft-bar")).to_be_hidden()
            name.fill("Несохранённое имя")
            toolbar.get_by_role("link", name="Отмена", exact=True).click()
            page.wait_for_url(catalog)
            self.assertIn("confirm", dialogs)
            self.assertIn("beforeunload", dialogs)
            self.assertEqual(errors, [])
            browser.close()
        self.product.refresh_from_db()
        self.alternative.refresh_from_db()
        self.assertEqual(self.product.category_id, destination.pk)
        self.assertEqual(self.alternative.category_id, destination.pk)
        self.assertEqual(self.product.name, "Новое имя товара")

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
            expect(page.locator("[data-catalog-pagination]")).to_contain_text("Показано 10 из 80 товаров")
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


    def test_category_panel_moves_multiple_products_to_archive(self):
        archive = Category.objects.create(name="Архив", is_active=False)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 390, "height": 780}, color_scheme="dark")
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + reverse("management_categories"))
            page.locator("[data-category-expand]").click()
            row = page.locator(f'[data-category-id="{self.paper.pk}"]')
            row.locator("[data-category-products]").click()
            panel = page.locator(f"#category-products-{self.paper.pk}")
            checks = panel.locator('[data-member-rows] input[type="checkbox"]')
            checks.nth(0).uncheck()
            checks.nth(1).uncheck()
            panel.locator(".cms-select-trigger").click()
            page.get_by_role("option", name="Архив", exact=True).click()
            panel.locator("[data-member-save]").click()
            expect(panel.locator("[data-member-status]")).to_contain_text("Привязки сохранены")
            expect(row.locator("[data-category-products]")).to_have_text("83")
            page.reload()
            expect(row.locator("[data-category-products]")).to_have_text("83")
            self.assertEqual(errors, [])
            browser.close()
        self.assertEqual(Product.objects.filter(category=archive).count(), 2)

    def test_load_more_keeps_selection_and_dynamically_loaded_products_work(self):
        filters = urlencode({"category": self.paper.pk, "q": "Пакет", "status": "published", "sort": "-name", "per_page": 25})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 850})
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + reverse("management_products") + "?" + filters)
            rows = page.locator("[data-product-row]")
            expect(rows).to_have_count(25)
            first = rows.first.locator("[name=ids]")
            first.check()
            more = page.locator("[data-catalog-more]")
            for count in (50, 75, 85):
                more.click()
                expect(rows).to_have_count(count)
                expect(first).to_be_checked()
            expect(more).to_have_count(0)
            last = rows.last
            expect(last).to_contain_text("Пакет 000")
            last.locator("[name=ids]").check()
            expect(page.locator("[data-catalog-selected]")).to_contain_text("2")
            last.locator(".catalog-product-name").click()
            frame = page.frame_locator("[data-editor-frame]")
            name = frame.locator('[name="name"]')
            expect(name).to_have_value("Пакет 000")
            name.fill("Пакет 000 обновлён")
            page.locator('[data-editor-save="close"]').click()
            expect(page.locator("#catalog-editor")).to_be_hidden()
            expect(last).to_contain_text("Пакет 000 обновлён")
            expect(page.locator("[data-catalog-selected]")).to_contain_text("2")
            page.get_by_role("button", name="Массовое действие:", exact=False).click()
            page.get_by_role("option", name="Изменить категорию").click()
            dialog = page.locator("[data-catalog-category-dialog]")
            dialog.get_by_role("button", name="Категория назначения:", exact=False).click()
            dialog.get_by_role("option", name=self.other.name, exact=True).click()
            dialog.get_by_role("button", name="Подтвердить").click()
            expect(rows).to_have_count(83)
            last.locator("[data-publication-action]").click()
            expect(rows).to_have_count(82)
            self.assertEqual(errors, [])
            browser.close()
        self.assertEqual(Product.objects.filter(category=self.other).count(), 2)
        self.assertTrue(Product.objects.filter(category=self.other, name="Пакет 000 обновлён").exists())
        self.assertNotEqual(Product.objects.get(sku="CAT-00001").status, Product.STATUS_PUBLISHED)

    def test_category_tree_works_without_product_permission(self):
        from django.contrib.auth.models import Permission
        staff = get_user_model().objects.create_user("category-only", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename="access_management_categories"))
        self.client.force_login(staff)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context()
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + reverse("management_categories"))
            expect(page.locator("[data-category-products]")).to_have_count(0)
            page.locator("[data-category-expand]").click()
            expect(page.locator(f'[data-category-id="{self.paper.pk}"]')).to_be_visible()
            page.locator("[data-category-search]").fill(self.other.name)
            expect(page.locator(f'[data-category-id="{self.paper.pk}"]')).to_be_hidden()
            self.assertEqual(errors, [])
            browser.close()

    def test_block_visual_editor_and_draft_modal(self):
        home = PageContent.objects.get(page="home")
        home.published_structure = [{"id": "test-block", "type": "heading", "content": {"text": "Public title"}}]
        home.is_visible = True
        home.save()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 390, "height": 780}, color_scheme="dark")
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + reverse("management_page_blocks", args=[home.pk]) + "?block=0")
            for label in ("Добавить блок", "Удалить", "Дублировать", "Переместить"):
                expect(page.get_by_role("button", name=label, exact=True)).to_have_count(0)
            expect(page.locator('[name="content-level"], [name="visibility-fields"]')).to_have_count(0)
            content = page.locator('[data-page-editor] [name="content-text"]')
            content.fill("Draft title")
            page.get_by_text("Оформление", exact=True).click()
            page.get_by_role("textbox", name="Цвет текста — HEX").fill("#123456")
            page.get_by_role("combobox", name="Готовый размер · Размер шрифта").select_option("24")
            page.get_by_role("button", name="Сохранить в черновик").click()
            expect(page.get_by_text("Есть изменения в черновике.")).to_be_visible()
            content.fill("Unsaved title")
            page.locator("[data-block-preview-open]").click()
            preview = page.locator("[data-block-preview]")
            expect(preview).to_be_visible()
            frame = preview.frame_locator("iframe")
            heading = frame.locator('[data-builder-block="test-block"]')
            expect(heading).to_have_text("Unsaved title")
            expect(heading).to_have_css("color", "rgb(18, 52, 86)")
            expect(heading).to_have_css("font-size", "24px")
            heading.press("Escape")
            expect(preview).to_be_hidden()
            expect(content).to_have_value("Unsaved title")
            page.get_by_role("button", name="Сохранить", exact=True).click()
            expect(page.get_by_text("Блок сохранён и опубликован.")).to_be_visible()
            expect(page.get_by_text("Неопубликованных изменений нет.")).to_be_visible()
            self.assertEqual(errors, [])
            browser.close()
        home.refresh_from_db()
        self.assertEqual(home.published_structure[0]["content"]["text"], "Unsaved title")
        self.assertEqual(home.published_structure[0]["styles"], {"color": "#123456", "font-size": "24px"})


if __name__ == "__main__":
    raise SystemExit(bool(DiscoverRunner(interactive=False).run_tests(["__main__"])))
