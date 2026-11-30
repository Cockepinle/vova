"""Publication transport and state checks on an isolated live server."""
from urllib.parse import parse_qs

from product_catalog_browser import settings, StaticLiveServerTestCase, DiscoverRunner, expect, sync_playwright
from django.contrib.auth import get_user_model
from django.urls import reverse
from store.models import AttributeDefinition, Category, DeliveryMethod, Employee, PageContent, PaymentMethod, Product, Promotion


class PublicationBrowserTests(StaticLiveServerTestCase):
    def test_publication_network_and_lists(self):
        staff = get_user_model().objects.create_superuser("publication-browser")
        self.client.force_login(staff)
        category = Category.objects.create(name="Publication root")
        child = Category.objects.create(name="Publication child", parent=category)
        products = [Product.objects.create(name=f"Publication item {i}", category=child, price=10,
                                           status=Product.STATUS_PUBLISHED) for i in range(2)]
        field = AttributeDefinition.objects.create(name="Publication property")
        promotion = Promotion.objects.create(title="Publication promo")
        delivery = DeliveryMethod.objects.get(code="pickup")
        payment = PaymentMethod.objects.get(code="invoice")
        employee = Employee.objects.create(name="Publication employee", role="Manager", status=Employee.STATUS_PUBLISHED)
        custom = PageContent.objects.create(page="custom-browser", slug="custom-browser", is_custom=True, title="Publication page")
        banner = PageContent.objects.get(page="home")
        banner.is_visible = True
        banner.save(update_fields=["is_visible"])
        legal = PageContent.objects.get(page="privacy")
        legal.is_visible = True
        legal.save(update_fields=["is_visible"])
        routes = [
            ("management_products", "", "product", products[0], "draft"),
            ("management_categories", "", "category", category, "hidden"),
            ("management_categories", "", "category", child, "hidden"),
            ("management_fields", "", "field", field, "hidden"),
            ("management_promotions", "", "promotion", promotion, "hidden"),
            ("management_employees", "", "employee", employee, "hidden"),
            ("management_delivery_methods", "", "delivery", delivery, "hidden"),
            ("management_payment_methods", "", "payment", payment, "hidden"),
            ("management_pages", "", "page", custom, "hidden"),
            ("management_pages", "?section=banners", "page", banner, "hidden"),
            ("management_pages", "?section=legal", "page", legal, "hidden"),
        ]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 850})
            context.add_init_script("""const NativeFormData = FormData;
                window.FormData = class extends NativeFormData {
                    constructor(form) { super(form); }
                };
            """)
            context.add_cookies([{"url": self.live_server_url, "name": settings.SESSION_COOKIE_NAME,
                                  "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value}])
            page = context.new_page()
            page.set_default_timeout(5000)
            errors = []
            console_errors = []
            server_errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.on("response", lambda response: server_errors.append(response.status) if response.status >= 500 else None)
            for index, (route, query, kind, record, hidden_status) in enumerate(routes):
                with self.subTest(route=route, kind=kind, pk=record.pk):
                    page.set_viewport_size({"width": 390 if index % 2 else 1440, "height": 850})
                    page.emulate_media(color_scheme="dark" if index % 2 else "light")
                    page.goto(self.live_server_url + reverse(route) + query)
                    if record is child:
                        branch = page.locator(f'[data-category-id="{category.pk}"] [data-category-branch]')
                        if branch.get_attribute("aria-expanded") != "true":
                            branch.click()
                        expect(branch).to_have_attribute("aria-expanded", "true")
                    endpoint = reverse("management_record_visibility", args=[kind, record.pk])
                    action = page.locator(f'[data-publication-action][formaction="{endpoint}"]')
                    for target, state in [("hide", hidden_status), ("show", "published")]:
                        action.scroll_into_view_if_needed()
                        scroll = page.evaluate("[scrollX, scrollY]")
                        original = page.url
                        page.evaluate("window.publicationMarker = 7")
                        with page.expect_response(lambda response: response.url.endswith(endpoint)) as pending:
                            action.click()
                        response = pending.value
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.request.method, "POST")
                        self.assertIsNone(response.request.redirected_from)
                        self.assertEqual(response.request.headers["accept"], "application/json")
                        payload = parse_qs(response.request.post_data)
                        self.assertEqual(payload["workspace_visibility"], [target])
                        self.assertTrue(payload["csrfmiddlewaretoken"][0])
                        self.assertEqual(response.json(), {"status": state})
                        expect(action).to_have_attribute("data-published", state)
                        expect(action.locator(".publication-open" if state == "published" else ".publication-closed")).to_be_visible()
                        expect(action).to_be_enabled()
                        expect(page).to_have_url(original)
                        self.assertEqual(page.evaluate("window.publicationMarker"), 7)
                        self.assertEqual(page.evaluate("[scrollX, scrollY]"), scroll)
                        page.reload()
                        expect(action).to_have_attribute("data-published", state)
                        if record is child:
                            expect(branch).to_have_attribute("aria-expanded", "true")

            page.goto(self.live_server_url + reverse("management_employees") + "?status=published")
            endpoint = reverse("management_record_visibility", args=["employee", employee.pk])
            action = page.locator(f'[data-publication-action][formaction="{endpoint}"]')
            action.click()
            expect(action).to_have_count(0)
            self.assertTrue(page.url.endswith("?status=published"))

            page.goto(self.live_server_url + reverse("management_categories"))
            branch = page.locator(f'[data-category-id="{category.pk}"] [data-category-branch]')
            expect(branch).to_have_attribute("aria-expanded", "true")
            for record in (category, child):
                page.locator(f'[data-category-id="{record.pk}"] [name="ids"]').check()
            page.locator('.bulk-bar select[name="action"] + .cms-select button').click()
            page.get_by_role("option", name="Скрыть", exact=True).click()
            page.locator(".bulk-bar [data-workspace-action]").click()
            expect(page.locator('[data-publication-action][data-published="hidden"]')).to_have_count(2)
            expect(branch).to_have_attribute("aria-expanded", "true")

            page.goto(self.live_server_url + reverse("management_products"))
            for product in products:
                page.locator(f'[data-product-row="{product.pk}"] [name="ids"]').check()
            page.locator('.bulk-bar select[name="action"] + .cms-select button').click()
            page.get_by_role("option", name="В черновик", exact=True).click()
            page.locator("[data-catalog-apply-bulk]").click()
            page.locator("[data-action-confirmation]").get_by_role("button", name="Подтвердить").click()
            expect(page.locator('[data-publication-action][data-published="draft"]')).to_have_count(2)
            self.assertEqual(console_errors, [])

            action = page.locator(f'[data-product-row="{products[0].pk}"] [data-publication-action]')
            endpoint = reverse("management_record_visibility", args=["product", products[0].pk])
            page.route("**" + endpoint, lambda route: route.fulfill(status=403, content_type="text/html", body="Forbidden"))
            action.click()
            expect(page.locator("[data-catalog-notice]")).to_have_class("publication-notice mgmt-message error")
            expect(action).to_have_attribute("data-published", "draft")
            expect(action).to_be_enabled()
            self.assertEqual(errors, [])
            self.assertEqual(server_errors, [])
            browser.close()


if __name__ == "__main__":
    raise SystemExit(bool(DiscoverRunner(interactive=False).run_tests(["__main__"])))
