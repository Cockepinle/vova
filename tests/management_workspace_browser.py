"""Chromium checks against an isolated Django live server."""
from io import BytesIO
from tempfile import TemporaryDirectory

from product_catalog_browser import settings, StaticLiveServerTestCase, DiscoverRunner, expect, sync_playwright
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image
from store.models import (
    AttributeDefinition, Category, CustomerRequest, DeliveryMethod, Employee,
    Order, PageContent, PaymentMethod, Product, Promotion, SiteMedia, VariantGroup,
)


media_directory = TemporaryDirectory()


@override_settings(MEDIA_ROOT=media_directory.name)
class ManagementWorkspaceBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        users = get_user_model()
        self.staff = users.objects.create_superuser("workspace-staff", email="staff@example.test")
        self.customer = users.objects.create_user("workspace-customer", email="customer@example.test")
        self.client.force_login(self.staff)
        self.category = Category.objects.create(name="Parent")
        self.child = Category.objects.create(name="Child", parent=self.category)
        self.product = Product.objects.create(name="Workspace product", category=self.category, price=10)
        self.promotion = Promotion.objects.create(title="Workspace campaign")
        self.field = AttributeDefinition.objects.create(name="Workspace attribute", value_type="text")
        self.group = VariantGroup.objects.create(name="Workspace variants")
        self.employee = Employee.objects.create(name="Workspace employee", role="Manager")
        self.order = Order.objects.create(user=self.customer, full_name="Buyer", phone="123", email=self.customer.email)
        self.quote = CustomerRequest.objects.create(name="Buyer", email=self.customer.email, text="Workspace request")
        self.delivery = DeliveryMethod.objects.create(name="Workspace delivery", code="workspace-delivery")
        self.payment = PaymentMethod.objects.create(name="Workspace payment", code="workspace-payment", kind=PaymentMethod.KIND_INVOICE)
        self.content = PageContent.objects.create(page="custom-workspace", slug="workspace", is_custom=True, title="Workspace page")
        photo = BytesIO()
        Image.new("RGB", (128, 128), "beige").save(photo, "PNG")
        self.media = SiteMedia.objects.create(title="Workspace photo", file=SimpleUploadedFile(
            "workspace.png", photo.getvalue(), content_type="image/png",
        ))

    def open_browser(self, browser):
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.add_cookies([{
            "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
            "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
        }])
        return context.new_page()

    def load(self, page, route, query=""):
        response = page.goto(self.live_server_url + reverse(route) + query)
        self.assertEqual(response.status, 200, route)

    def test_sections_and_breakpoints(self):
        routes = [
            ("management_categories", self.category.name, ""),
            ("management_fields", self.field.name, ""),
            ("management_variant_groups", self.group.name, ""),
            ("management_promotions", self.promotion.title, ""),
            ("management_employees", self.employee.name, ""),
            ("management_orders", self.order.number, ""),
            ("management_customers", self.customer.username, ""),
            ("management_requests", "№" + str(self.quote.pk), ""),
            ("management_delivery_methods", self.delivery.name, ""),
            ("management_payment_methods", self.payment.name, ""),
            ("management_pages", self.content.title, ""),
            ("management_pages", self.content.title, "?section=banners"),
            ("management_pages", self.content.title, "?section=images"),
            ("management_pages", None, "?section=legal"),
            ("management_pages", None, "?section=blocks"),
            ("management_settings", None, ""),
            ("management_settings", None, "?tab=brand"),
            ("management_dashboard", None, ""),
            ("management_media", self.media.title, ""),
            ("management_products", None, ""),
            ("management_product_import", None, ""),
        ]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = self.open_browser(browser)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            for route, name, query in routes:
                with self.subTest(route=route, query=query):
                    self.load(page, route, query)
                    for width in (320, 390, 768, 1440):
                        page.set_viewport_size({"width": width, "height": 800})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width, (route, query))
                    if name:
                        page.set_viewport_size({"width": 390, "height": 800})
                        if route == "management_media":
                            page.locator(".media-summary").filter(has_text=name).click()
                            page.get_by_role("link", name="Редактировать файл").click()
                        else:
                            page.get_by_role("link", name=name, exact=True).first.click()
                        dialog = page.locator("#management-record-editor")
                        frame = dialog.frame_locator("iframe")
                        expect(dialog).to_be_visible()
                        expect(frame.locator("body[data-management-embedded]")).to_be_visible()
                        self.assertTrue(frame.locator("body").evaluate(
                            "el => el.ownerDocument.documentElement.scrollWidth <= el.ownerDocument.documentElement.clientWidth"
                        ), (route, query))
                        expect(dialog.get_by_role("button", name="Отмена")).to_be_in_viewport()
                        dialog.get_by_role("button", name="Отмена").click()
                        expect(dialog).not_to_be_visible()
            browser.close()
            self.assertEqual(errors, [])

    def test_media_card_actions_and_company_address(self):
        self.category.image_media = self.media
        self.category.save(update_fields=["image_media"])
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = self.open_browser(browser)
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            self.load(page, "management_media")
            upload = page.locator("[data-library-upload]")
            image_bytes = self.media.file.read()
            self.media.file.close()
            upload.locator('input[type="file"]').set_input_files({
                "name": "new.png", "mimeType": "image/png", "buffer": image_bytes,
            })
            upload.get_by_role("button", name="Загрузить").click()
            expect(upload.locator("[data-library-status]")).to_contain_text("Загружено: 1 из 1")
            cards = page.locator("[data-library-item]")
            expect(cards).to_have_count(2)
            expect(cards.locator("details[open]")).to_have_count(0)
            used = cards.filter(has_text=self.media.title)
            uploaded = cards.filter(has_text="new.png")
            for width in (1440, 768, 390, 360):
                page.set_viewport_size({"width": width, "height": 800})
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            used.locator("summary").click()
            expect(used.locator("details")).to_have_attribute("open", "")
            expect(uploaded.locator(".media-details")).to_be_hidden()
            expect(used.get_by_role("button", name="Удалить файл")).to_be_disabled()
            expect(used.get_by_text("Файл используется.", exact=False)).to_be_visible()
            with page.expect_popup() as popup_info:
                used.get_by_role("link", name="Открыть файл").click()
            popup = popup_info.value
            expect(popup).to_have_url(self.live_server_url + self.media.file.url)
            popup.close()
            used.get_by_role("button", name="Копировать ссылку").click()
            expect(used.get_by_role("button", name="Ссылка скопирована")).to_be_visible()
            self.assertEqual(page.evaluate("navigator.clipboard.readText()"), self.live_server_url + self.media.file.url)
            used.locator("summary").click()
            expect(used.locator(".media-details")).to_be_hidden()
            uploaded.locator("summary").click()
            uploaded.get_by_role("link", name="Редактировать файл").click()
            dialog = page.locator("#management-record-editor")
            editor = dialog.frame_locator("iframe")
            title = "Длинное название " * 8
            editor.locator('[name="title"]').fill(title)
            editor.locator('[name="file"]').set_input_files({
                "name": "replacement.png", "mimeType": "image/png", "buffer": image_bytes,
            })
            dialog.get_by_role("button", name="Сохранить и закрыть").click()
            expect(dialog).to_be_hidden()
            replacement = cards.filter(has_text=title.strip())
            expect(replacement).to_have_attribute("data-file-name", "replacement.png")
            expect(replacement.locator("[data-library-title]")).to_have_css("text-overflow", "ellipsis")
            replacement.locator("summary").click()
            replacement.get_by_role("button", name="Удалить файл").click()
            page.locator("[data-action-confirmation]").get_by_role("button", name="Удалить").click()
            expect(cards).to_have_count(1)

            self.load(page, "management_settings")
            address = page.get_by_label("Юридический адрес")
            address.fill("Москва, ул. Тестовая, д. 5")
            page.get_by_role("button", name="Сохранить настройки").click()
            expect(address).to_have_value("Москва, ул. Тестовая, д. 5")
            self.load(page, "contacts")
            expect(page.get_by_text("Юридический адрес: Москва, ул. Тестовая, д. 5")).to_be_visible()
            self.assertEqual(errors, [])
            browser.close()

    def test_category_tree_and_nested_editors(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = self.open_browser(browser)
            self.load(page, "management_categories")
            tree = page.locator(f'[data-category-id="{self.category.pk}"]')
            branch = tree.locator("[data-category-branch]")
            branch.click()
            tree.locator('[name="ids"]').check()
            page.get_by_role("link", name="Parent", exact=True).click()
            dialog = page.locator("#management-record-editor")
            frame = dialog.frame_locator("iframe")
            form = frame.locator("[data-management-primary]")
            form.locator('[name="name"]').fill("Parent renamed")
            form.get_by_role("link", name="+ Подкатегория").click()
            nested = frame.locator("#management-record-editor")
            child = nested.frame_locator("iframe").locator("[data-management-primary]")
            expect(child.locator('[name="parent"]')).to_have_value(str(self.category.pk))
            child.locator('[name="name"]').fill("Nested child")
            nested.get_by_role("button", name="Сохранить и закрыть").click()
            expect(nested).not_to_be_visible()
            expect(form.locator('[name="name"]')).to_have_value("Parent renamed")
            dialog.get_by_role("button", name="Сохранить и закрыть").click()
            expect(dialog).not_to_be_visible()
            expect(page.get_by_role("link", name="Nested child", exact=True)).to_be_visible()
            expect(branch).to_have_attribute("aria-expanded", "true")
            expect(tree.locator('[name="ids"]')).to_be_checked()
            tree.locator("[data-publication-action]").click()
            expect(tree.locator("[data-publication-action]")).to_have_attribute("data-published", "hidden")

            self.load(page, "management_products")
            page.get_by_role("link", name=self.product.name).click()
            product_dialog = page.locator("#catalog-editor")
            product_frame = product_dialog.frame_locator("iframe")
            product = product_frame.locator("[data-embedded-editor]")
            product.locator('[name="name"]').fill("Unsaved product title")
            product_frame.get_by_role("tab", name="Категории").click()
            product.get_by_role("link", name="+ Создать категорию").click()
            nested = product_frame.locator("#management-record-editor")
            nested.frame_locator("iframe").locator('[name="name"]').fill("New related category")
            nested.get_by_role("button", name="Сохранить и закрыть").click()
            try:
                expect(nested).not_to_be_visible()
            except AssertionError as error:
                status = nested.locator("[data-editor-status]").text_content()
                errors = nested.frame_locator("iframe").locator(".errorlist").all_text_contents()
                raise AssertionError(f"Related category editor: {status!r} {errors!r}") from error
            expect(product.locator('[name="category"] option:checked')).to_have_text("New related category")
            expect(product.locator('[name="name"]')).to_have_value("Unsaved product title")
            product_dialog.get_by_role("button", name="Сохранить и закрыть").click()
            expect(product_dialog).not_to_be_visible()
            expect(page.get_by_role("link", name="Unsaved product title")).to_be_visible()

            self.load(page, "management_promotions")
            page.get_by_role("link", name=self.promotion.title).click()
            form.locator('[name="title"]').fill("Draft promotion")
            form.get_by_role("link", name="Создать и добавить товар").click()
            nested = frame.locator("#management-record-editor")
            nested_frame = nested.frame_locator("iframe")
            nested_frame.locator('[name="name"]').fill("New promotion product")
            nested_frame.get_by_role("tab", name="Категории").click()
            nested_frame.locator('[name="category"]').select_option(str(self.category.pk))
            nested_frame.get_by_role("tab", name="Цены", exact=True).click()
            nested_frame.locator('[name="price"]').fill("12")
            nested.get_by_role("button", name="Сохранить и закрыть").click()
            expect(nested).not_to_be_visible()
            expect(form.locator('[name="title"]')).to_have_value("Draft promotion")
            expect(form.locator("[data-promotion-selection]")).to_contain_text("New promotion product")
            dialog.get_by_role("button", name="Сохранить и закрыть").click()
            expect(dialog).not_to_be_visible()
            expect(page.get_by_role("link", name="Draft promotion")).to_be_visible()
            page.get_by_role("button", name="Удалить").click()
            page.locator("[data-action-confirmation]").get_by_role("button", name="Удалить").click()
            expect(page.get_by_role("link", name="Draft promotion")).to_have_count(0)
            browser.close()

    def test_records_save_and_filtered_page_stays_open(self):
        for index in range(13):
            Employee.objects.create(name=f"Workspace employee {index:02}", role="Manager")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = self.open_browser(browser)
            dialog = page.locator("#management-record-editor")
            frame = dialog.frame_locator("iframe")
            save_close = dialog.get_by_role("button", name="Сохранить и закрыть")
            records = [
                ("management_fields", self.field.name, "name", "Updated attribute"),
                ("management_variant_groups", self.group.name, "name", "Updated variants"),
                ("management_customers", self.customer.username, "first_name", "Updated customer"),
                ("management_requests", "№" + str(self.quote.pk), "name", "Updated contact"),
                ("management_delivery_methods", self.delivery.name, "name", "Updated delivery"),
                ("management_payment_methods", self.payment.name, "name", "Updated payment"),
                ("management_pages", self.content.title, "title", "Updated page"),
                ("management_media", self.media.title, "title", "Updated photo"),
            ]
            for route, label, field, value in records:
                with self.subTest(route=route):
                    self.load(page, route)
                    if route == "management_media":
                        page.locator(".media-summary").filter(has_text=label).click()
                        page.get_by_role("link", name="Редактировать файл").click()
                    else:
                        page.get_by_role("link", name=label, exact=True).first.click()
                    original = page.url
                    frame.locator(f'[name="{field}"]').fill(value)
                    save_close.click()
                    expect(dialog).not_to_be_visible()
                    expect(page).to_have_url(original)
                    if route == "management_media":
                        expect(page.locator(".media-summary").filter(has_text=value)).to_be_visible()
                    else:
                        expect(page.get_by_role("link", name=value, exact=True)).to_be_visible()

            self.load(page, "management_orders")
            page.get_by_role("link", name=self.order.number, exact=True).click()
            frame.locator('[name="comment"]').fill("Updated order comment")
            frame.get_by_role("button", name="Сохранить комментарий").click()
            expect(dialog.locator("[data-editor-status]")).to_have_text("Комментарий заказчика сохранён.")
            expect(frame.locator('[name="comment"]')).to_have_value("Updated order comment")
            dialog.get_by_role("button", name="Отмена").click()

            self.load(page, "management_employees", "?q=Workspace+employee&page=2")
            original = page.url
            row = page.get_by_role("row").filter(has_text="Workspace employee 12")
            row.locator('[name="ids"]').check()
            row.get_by_role("link", name="Workspace employee 12", exact=True).click()
            frame.locator('[name="name"]').fill("Workspace employee 12 updated")
            save_close.click()
            expect(dialog).not_to_be_visible()
            expect(page).to_have_url(original)
            expect(page.get_by_role("row").filter(has_text="Workspace employee 12 updated").locator('[name="ids"]')).to_be_checked()
            browser.close()


if __name__ == "__main__":
    raise SystemExit(bool(DiscoverRunner(interactive=False).run_tests(["__main__"])))
