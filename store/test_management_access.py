import re
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.test import Client, TestCase
from django.urls import reverse

from .access import SECTION_PERMISSIONS
from .models import Category, CustomerRequest, Order, PageContent, Product


PASSWORD = "Frost!Copper-482"
User = get_user_model()


class ManagementSectionAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("primary-admin", password=PASSWORD)
        cls.customer = User.objects.create_user("buyer@example.test", "buyer@example.test", PASSWORD)
        cls.order = Order.objects.create(user=cls.customer, total=100)
        cls.quote = CustomerRequest.objects.create(name="Buyer", text="Quote", email=cls.customer.email)
        cls.category = Category.objects.create(name="Category", slug="category")
        cls.product = Product.objects.create(name="Hidden product", category=cls.category, price=10)
        cls.draft = PageContent.objects.create(page="custom-test", is_custom=True, slug="draft", is_visible=False)

    def login(self, client, username, password=PASSWORD):
        return client.post(reverse("management_login"), {"username": username, "password": password})

    def staff_payload(self, **overrides):
        return {
            "username": "quote-operator", "email": "operator@example.test", "is_active": "on",
            "password1": PASSWORD, "password2": PASSWORD,
            "sections": [SECTION_PERMISSIONS["orders"], SECTION_PERMISSIONS["requests"]],
            **overrides,
        }

    def create_operator(self):
        self.client.force_login(self.admin)
        self.assertRedirects(
            self.client.post(reverse("management_user_new"), self.staff_payload()),
            reverse("management_users"),
        )
        return User.objects.get(username="quote-operator")

    def test_orders_sidebar_group_follows_section_permissions(self):
        routes = {section: reverse(f"management_{section}") for section in ("orders", "requests")}
        scenarios = {
            "admin": routes.keys(),
            "both": routes.keys(),
            "orders-only": ("orders",),
            "requests-only": ("requests",),
            "neither": (),
        }
        for scenario, allowed in scenarios.items():
            with self.subTest(scenario=scenario):
                account = self.admin
                if scenario != "admin":
                    account = User.objects.create_user(scenario, is_staff=True)
                    account.user_permissions.add(*Permission.objects.filter(
                        content_type__app_label="store",
                        codename__in=[SECTION_PERMISSIONS[section].split(".")[1] for section in allowed],
                    ))
                self.client.force_login(account)
                response = self.client.get(reverse("management_dashboard"))
                sidebar = response.content.decode().split('id="management-navigation"', 1)[1].split("</nav>", 1)[0]
                group = re.search(
                    r'<details\b[^>]*>\s*<summary aria-label="Управление заказами".*?</details>',
                    sidebar,
                    re.DOTALL,
                )
                if allowed:
                    self.assertIsNotNone(group)
                    links = re.findall(r'<a\b[^>]*\bhref="([^"]+)"', group[0])
                    self.assertEqual(links, [routes[section] for section in allowed])
                else:
                    self.assertIsNone(group)
                for section, url in routes.items():
                    self.assertEqual(sidebar.count(f'href="{url}"'), int(section in allowed))
                    page = self.client.get(url)
                    self.assertEqual(page.status_code, 200 if section in allowed else 403)
                    if section in allowed:
                        label = {"orders": "Заказы", "requests": "Запросы на КП"}[section]
                        self.assertContains(page, f'href="{url}" title="{label}" aria-current="page"')

    def test_dashboard_tiles_link_to_matching_lists_and_respect_permissions(self):
        published = Product.objects.create(name="Published product", category=self.category, price=10,
                                           status=Product.STATUS_PUBLISHED)
        Product.objects.create(name="Unavailable product", category=self.category, price=10,
                               status=Product.STATUS_HIDDEN)
        processing = Order.objects.create(user=self.customer, status=Order.STATUS_PROCESSING)
        Order.objects.create(user=self.customer, status=Order.STATUS_CHECKOUT_STARTED)
        Order.objects.create(user=self.customer, status=Order.STATUS_PAID)
        self.client.force_login(self.admin)
        dashboard_url = reverse("management_dashboard")
        dashboard = self.client.get(dashboard_url)
        for section in ("products", "categories", "orders", "employees", "requests", "fields"):
            url = reverse(f"management_{section}")
            self.assertContains(dashboard, f'class="dashboard-stat-link" href="{url}"')
            self.assertEqual(self.client.get(url).status_code, 200)
        for section, status, item in (
            ("products", Product.STATUS_PUBLISHED, published),
            ("products", Product.STATUS_DRAFT, self.product),
            ("orders", Order.STATUS_NEW, self.order),
            ("orders", Order.STATUS_PROCESSING, processing),
        ):
            with self.subTest(section=section, status=status):
                url = f'{reverse(f"management_{section}")}?status={status}'
                self.assertContains(dashboard, f'class="dashboard-stat-link" href="{url}"')
                result = self.client.get(url)
                self.assertEqual(result.context["status"], status)
                self.assertEqual(list(result.context["page"]), [item])
        self.assertEqual(dashboard.context["stats"]["new_orders"], 1)
        self.assertEqual(dashboard.context["stats"]["processing_orders"], 1)
        self.assertContains(dashboard, "<article><span>Выручка</span>")

        operator = User.objects.create_user("orders-tiles-operator", is_staff=True)
        operator.user_permissions.add(Permission.objects.get(codename=SECTION_PERMISSIONS["orders"].split(".")[1]))
        self.client.force_login(operator)
        dashboard = self.client.get(dashboard_url)
        self.assertContains(dashboard, 'class="dashboard-stat-link"', count=3)
        for section in ("products", "categories", "employees", "requests", "fields"):
            url = reverse(f"management_{section}")
            self.assertNotContains(dashboard, f'class="dashboard-stat-link" href="{url}')
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_staff_lifecycle_and_scoped_access(self):
        self.assertEqual(self.login(self.client, self.admin.username).status_code, 302)
        for route in ("management_products", "management_categories", "management_settings",
                      "management_orders", "management_requests", "management_users", "admin:index"):
            self.assertEqual(self.client.get(reverse(route)).status_code, 200, route)
        self.assertContains(self.client.get(reverse("management_user_new")), 'type="checkbox"')
        account = self.create_operator()
        self.assertTrue(account.is_staff)
        self.assertFalse(account.is_superuser)
        self.assertTrue(account.check_password(PASSWORD))
        self.assertNotEqual(account.password, PASSWORD)
        self.assertNotContains(self.client.get(reverse("management_users")), self.customer.username)

        operator = Client()
        self.assertEqual(self.login(operator, account.username).status_code, 302)
        dashboard = operator.get(reverse("management_dashboard"))
        for route in ("management_orders", "management_requests"):
            self.assertContains(dashboard, reverse(route))
            self.assertEqual(operator.get(reverse(route)).status_code, 200)
        for route in ("management_products", "management_categories", "management_settings", "management_users"):
            self.assertNotContains(dashboard, 'href="' + reverse(route) + '"')
            self.assertEqual(operator.get(reverse(route)).status_code, 403, route)
        self.assertNotContains(dashboard, "Пользовательские поля")
        for route, args in (
            ("management_product_new", []), ("management_product_edit", [self.product.pk]),
            ("management_product_delete", [self.product.pk]), ("management_media_upload_api", []),
            ("management_record_visibility", ["product", self.product.pk]),
            ("management_user_edit", [account.pk]), ("admin:auth_user_change", [self.admin.pk]),
        ):
            self.assertEqual(operator.post(reverse(route, args=args)).status_code, 403, route)

        self.assertEqual(operator.get(reverse("api_management_orders")).status_code, 200)
        self.assertEqual(operator.get(reverse("api_management_order_detail", args=[self.order.pk])).status_code, 200)
        self.assertEqual(operator.get(reverse("management_orders_export"), {"scope": "all"}).status_code, 200)
        self.assertEqual(operator.post(reverse("management_order_detail", args=[self.order.pk]),
                                       {"comment": "Reviewed"}).status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.comment, "Reviewed")
        self.assertEqual(operator.get(reverse("management_request_detail", args=[self.quote.pk])).status_code, 200)
        self.assertEqual(operator.post(reverse("management_request_bulk"), {
            "action": CustomerRequest.STATUS_PROCESSING, "ids": [self.quote.pk],
        }).status_code, 302)
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, CustomerRequest.STATUS_PROCESSING)
        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            self.quote.attachment.save("specification.pdf", ContentFile(b"quote attachment"))
            download = reverse("management_request_attachment", args=[self.quote.pk])
            self.assertEqual(operator.get(download).getvalue(), b"quote attachment")
            self.assertEqual(Client().get(download).status_code, 302)
        self.assertEqual(operator.get(reverse("product_detail", args=[self.product.slug]), {"preview": "1"}).status_code, 404)
        self.assertEqual(operator.get(reverse("custom_page", args=[self.draft.slug]), {"preview": "1"}).status_code, 404)

        edit = reverse("management_user_edit", args=[account.pk])
        orders_only = self.staff_payload(password1="", password2="", sections=[SECTION_PERMISSIONS["orders"]])
        self.assertRedirects(self.client.post(edit, orders_only), reverse("management_users"))
        self.assertEqual(operator.get(reverse("management_requests")).status_code, 403)
        self.assertEqual(operator.get(download).status_code, 403)
        self.assertEqual(operator.post(reverse("management_request_bulk"), {
            "action": "delete", "ids": [self.quote.pk],
        }).status_code, 403)
        self.assertTrue(CustomerRequest.objects.filter(pk=self.quote.pk).exists())
        self.assertEqual(operator.get(reverse("api_management_orders")).status_code, 200)
        self.assertEqual(operator.get("/media/requests/specification.pdf").status_code, 403)
        self.assertEqual(operator.get("/media/REQUESTS/specification.pdf").status_code, 403)
        self.assertRedirects(self.client.post(edit, {
            **orders_only, "is_active": "", "password1": "Change!Mirror-807", "password2": "Change!Mirror-807",
        }), reverse("management_users"))
        self.assertEqual(operator.get(reverse("management_orders")).status_code, 302)
        self.assertEqual(self.login(Client(), account.username, "Change!Mirror-807").status_code, 200)
        self.assertRedirects(self.client.post(edit, orders_only), reverse("management_users"))
        self.assertEqual(self.login(Client(), account.username, "Change!Mirror-807").status_code, 302)

    def test_quote_permission_does_not_grant_order_access(self):
        account = self.create_operator()
        account.user_permissions.remove(Permission.objects.get(codename="access_management_orders"))
        self.client.force_login(account)
        self.assertEqual(self.client.get(reverse("management_requests")).status_code, 200)
        for route in ("management_orders", "api_management_orders", "management_orders_export"):
            self.assertEqual(self.client.get(reverse(route)).status_code, 403)
        self.assertEqual(self.client.post(reverse("management_order_bulk")).status_code, 403)

    def test_delegated_manager_cannot_grant_more_access_or_take_over_accounts(self):
        manager = self.create_operator()
        manager.user_permissions.add(Permission.objects.get(codename="access_management_users"))
        privileged = User.objects.create_user("catalog-manager", is_staff=True)
        privileged.user_permissions.add(Permission.objects.get(codename="access_management_products"))
        self.client.force_login(manager)
        self.assertEqual(self.client.get(reverse("management_users")).status_code, 200)
        for account in (self.admin, manager, privileged):
            url = reverse("management_user_edit", args=[account.pk])
            self.assertEqual(self.client.post(url, self.staff_payload()).status_code, 403)
        for section in ("users", "products"):
            response = self.client.post(reverse("management_user_new"), self.staff_payload(
                username="forged", sections=[SECTION_PERMISSIONS[section]],
            ))
            self.assertTrue(response.context["form"].has_error("sections"))
        self.assertFalse(User.objects.filter(username="forged").exists())
        response = self.client.post(reverse("management_user_new"), self.staff_payload(
            username="weak", password1="123456", password2="123456",
        ))
        self.assertTrue(response.context["form"].has_error("password1"))

    def test_customer_login_preserved_and_storefront_cannot_authenticate_staff(self):
        account = self.create_operator()
        guest = Client()
        self.assertEqual(guest.post(reverse("account_login"), {
            "email": account.username, "password": PASSWORD,
        }, content_type="application/json").status_code, 400)
        self.assertEqual(guest.post(reverse("account_password_reset"), {
            "email": account.email,
        }, content_type="application/json").status_code, 404)
        self.assertEqual(guest.post(reverse("account_login"), {
            "email": self.customer.email, "password": PASSWORD,
        }, content_type="application/json").status_code, 200)
        self.assertEqual(guest.get(reverse("management_orders")).status_code, 302)
