"""Run the CMS visual and menu regression checks on an isolated live server."""
import os
from pathlib import Path

from product_catalog_browser import settings, StaticLiveServerTestCase, DiscoverRunner, expect, sync_playwright

from django.contrib.auth import get_user_model
from django.urls import reverse

from store.models import Category, Product


class ManagementDesignBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        staff = get_user_model().objects.create_user("design-staff", is_staff=True)
        self.client.force_login(staff)
        self.category = Category.objects.create(name="Packaging")
        for index in range(15):
            Category.objects.create(name=f"Category {index:02}")
        self.item = Product.objects.create(
            name="Packaging for warehouse and transport", category=self.category, price=10,
            image_url="/assets/nonexistent.png", sku="BOX-234",
        )

    def check_bounds(self, menu):
        bounds = menu.evaluate("(node) => node.getBoundingClientRect().toJSON()")
        viewport = menu.evaluate("(node) => ({width: node.ownerDocument.defaultView.innerWidth, height: node.ownerDocument.defaultView.innerHeight})")
        self.assertGreaterEqual(bounds["x"], 0)
        self.assertGreaterEqual(bounds["y"], 0)
        self.assertLessEqual(bounds["x"] + bounds["width"], viewport["width"])
        self.assertLessEqual(bounds["y"] + bounds["height"], viewport["height"])
        self.assertGreaterEqual(menu.evaluate("(node) => parseFloat(getComputedStyle(node).borderTopLeftRadius)"), 12)

    def test_columns_search_and_popup_geometry_in_both_themes(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
            context.add_cookies([{
                "url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value,
            }])
            page = context.new_page()
            page.set_default_timeout(5500)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            screenshots = os.environ.get("PAKLINE_DESIGN_SCREENSHOTS")
            output = Path(screenshots) if screenshots else None
            if output:
                output.mkdir(parents=True, exist_ok=True)
            catalog = self.live_server_url + reverse("management_products")
            page.goto(catalog)
            table = page.locator(".catalog-table-wrap")
            columns = page.get_by_role("button", name="Столбцы", exact=True)
            menu = page.locator(".cms-column-menu")
            price = table.locator('[data-column="cost"]')
            row = page.locator(f'[data-product-row="{self.item.pk}"]')
            dialog = page.locator("#catalog-editor")
            frame = dialog.frame_locator("iframe")
            for theme in ("light", "dark"):
                page.evaluate("(theme) => localStorage.setItem('pakline-theme', theme)", theme)
                page.reload()
                expect(page.locator("html")).to_have_attribute("data-theme", theme)
                for width in (1440, 768, 320):
                    with self.subTest(theme=theme, width=width):
                        page.set_viewport_size({"width": width, "height": 850})
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                        expect(price).to_be_hidden()
                        if width == 1440:
                            self.assertTrue(table.evaluate("(node) => node.scrollWidth <= node.clientWidth"))
                            if output:
                                page.screenshot(path=output / f"{theme}-catalog.png")
                        expect(row.locator("[data-catalog-photo]")).to_be_hidden()
                        expect(row.locator(".catalog-thumbnail svg")).to_be_visible()
                        columns.click()
                        expect(menu).to_be_visible()
                        self.check_bounds(menu)
                        menu.get_by_role("checkbox", name="Себестоимость").check()
                        expect(price).to_be_visible()
                        page.keyboard.press("Escape")
                        expect(menu).to_be_hidden()
                        page.reload()
                        expect(price).to_be_visible()
                        columns.click()
                        menu.get_by_role("button", name="По умолчанию").click()
                        page.keyboard.press("Escape")
                        expect(price).to_be_hidden()

                        bulk = page.locator('.bulk-bar select[name="action"] + .cms-select .cms-select-trigger')
                        expect(bulk).to_be_disabled()
                        row.locator('[name="ids"]').check()
                        expect(page.locator("[data-catalog-selected]")).to_have_text("Выбрано: 1")
                        bulk.press("ArrowDown")
                        menu_bulk = page.locator("#" + bulk.get_attribute("aria-controls"))
                        expect(menu_bulk).to_be_visible()
                        self.check_bounds(menu_bulk)
                        page.keyboard.press("ArrowDown")
                        page.keyboard.press("Enter")
                        expect(page.locator('select[name="action"]')).to_have_value("published")
                        expect(menu_bulk).to_be_hidden()
                        bulk.click()
                        page.get_by_role("heading", name="Товары", exact=True).click()
                        expect(menu_bulk).to_be_hidden()

                        expect(row.locator("[data-publication-action]")).to_have_attribute("data-published", "draft")

                        row.locator(".catalog-product-name").click()
                        frame.get_by_role("tab", name="Категории").click()
                        category = frame.get_by_role("button", name="Категория: Packaging")
                        category.click()
                        chooser = frame.locator("#" + category.get_attribute("aria-controls"))
                        expect(chooser).to_be_visible()
                        self.check_bounds(chooser)
                        if output and width == 320:
                            page.screenshot(path=output / f"{theme}-mobile-editor.png")
                        chooser.get_by_role("searchbox").fill("Category 14")
                        expect(chooser.get_by_role("option")).to_have_count(1)
                        chooser.get_by_role("searchbox").press("Escape")
                        expect(dialog).to_be_visible()
                        expect(chooser).to_be_hidden()
                        dialog.get_by_role("button", name="Отмена").click()
                        row.locator('[name="ids"]').uncheck()

                page.goto(self.live_server_url + reverse("management_delivery_methods"))
                expect(page.locator('[data-column="provider"]')).to_be_hidden()
                page.get_by_role("button", name="Столбцы", exact=True).click()
                page.locator(".cms-column-menu").get_by_role("checkbox", name="Provider", exact=True).check()
                expect(page.locator('[data-column="provider"]')).to_be_visible()
                page.reload()
                expect(page.locator('[data-column="provider"]')).to_be_visible()
                page.get_by_role("button", name="Столбцы", exact=True).click()
                page.locator(".cms-column-menu").get_by_role("button", name="По умолчанию").click()
                for route in (
                    "management_dashboard", "management_categories", "management_fields",
                    "management_variant_groups", "management_promotions", "management_employees",
                    "management_orders", "management_customers", "management_requests", "management_pages",
                    "management_settings", "management_media", "management_payment_methods",
                ):
                    page.goto(self.live_server_url + reverse(route))
                    expect(page.locator("html")).to_have_attribute("data-theme", theme)
                    for width in (320, 768, 1440):
                        page.set_viewport_size({"width": width, "height": 850})
                        try:
                            page.wait_for_function("document.documentElement.scrollWidth <= innerWidth", timeout=1000)
                        except Exception:
                            offenders = page.evaluate("""() => [...document.querySelectorAll('body *')]
                                .filter(el => el.getBoundingClientRect().right > innerWidth && !el.closest('.table-wrap'))
                                .slice(0, 12).map(el => el.tagName + '.' + el.className)""")
                            self.fail(f"{route} {theme} {width}: {offenders}")
                page.goto(catalog)
            self.assertEqual(errors, [])
            browser.close()


if __name__ == "__main__":
    raise SystemExit(bool(DiscoverRunner(interactive=False).run_tests(["__main__"])))
