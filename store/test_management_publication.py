from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .models import AttributeDefinition, Category, DeliveryMethod, Employee, PageContent, PaymentMethod, Product, Promotion


class PublicationTests(TestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_superuser("publication")
        self.client.force_login(self.staff)
        self.guest = Client()
        self.category = Category.objects.create(name="Publication category")
        self.child = Category.objects.create(name="Publication child", parent=self.category)
        self.product = Product.objects.create(
            name="Publication item", category=self.child, price=10, status=Product.STATUS_PUBLISHED,
        )

    def set_visibility(self, kind, record, target, expected, client=None):
        response = (client or self.client).post(
            reverse("management_record_visibility", args=[kind, record.pk]),
            {"workspace_visibility": target}, headers={"Accept": "application/json"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": expected})
        record.refresh_from_db()

    def test_public_product_and_category_branch(self):
        url = reverse("product_detail", args=[self.product.slug])
        self.assertEqual(self.guest.get(url).status_code, 200)
        self.set_visibility("product", self.product, "hide", Product.STATUS_DRAFT)
        self.assertEqual(self.product.status, Product.STATUS_DRAFT)
        self.assertEqual(self.guest.get(url).status_code, 404)
        self.set_visibility("product", self.product, "show", Product.STATUS_PUBLISHED)
        for category in (self.category, self.child):
            self.set_visibility("category", category, "hide", "hidden")
            self.assertFalse(category.is_active)
            self.assertEqual(self.guest.get(url).status_code, 404)
            self.set_visibility("category", category, "show", "published")
            self.assertTrue(category.is_active)
            self.assertEqual(self.guest.get(url).status_code, 200)

    def test_public_promotions_employees_pages_and_banners(self):
        promotion = Promotion.objects.create(title="Publication promotion")
        employee = Employee.objects.create(name="Publication employee", role="Manager", status=Employee.STATUS_PUBLISHED)
        page = PageContent.objects.create(page="custom-pubtest", slug="pubtest", is_custom=True, title="Publication page")
        legal = PageContent.objects.get(page="privacy")
        for kind, record, url in (
            ("promotion", promotion, reverse("promotion_detail", args=[promotion.pk])),
            ("page", page, reverse("custom_page", args=[page.slug])),
            ("page", legal, reverse("document_page", args=[legal.page])),
        ):
            self.set_visibility(kind, record, "hide", "hidden")
            self.assertEqual(self.guest.get(url).status_code, 404)
            self.set_visibility(kind, record, "show", "published")
            self.assertEqual(self.guest.get(url).status_code, 200)
        banner = PageContent.objects.get(page="home")
        banner.hero_label = "Publication banner label"
        banner.save(update_fields=["hero_label"])
        self.set_visibility("page", banner, "show", "published")
        self.assertContains(self.guest.get(reverse("home")), banner.hero_label)
        self.set_visibility("page", banner, "hide", "hidden")
        self.assertNotContains(self.guest.get(reverse("home")), banner.hero_label)
        self.set_visibility("employee", employee, "hide", Employee.STATUS_HIDDEN)
        self.assertNotContains(self.guest.get(reverse("team")), employee.name)
        self.set_visibility("employee", employee, "show", Employee.STATUS_PUBLISHED)
        self.assertContains(self.guest.get(reverse("team")), employee.name)

    def test_field_and_checkout_method_flags(self):
        field = AttributeDefinition.objects.create(name="Publication material", value_type="text", is_filterable=True)
        self.child.filter_attributes.add(field)
        self.product.attributes.create(attribute=field, value_text="Publication field value")
        url = reverse("catalog")
        self.set_visibility("field", field, "show", "published")
        self.assertContains(self.guest.get(url), "Publication field value")
        self.set_visibility("field", field, "hide", "hidden")
        self.assertNotContains(self.guest.get(url), "Publication field value")
        for kind, record, field in (
            ("payment", PaymentMethod.objects.get(code="invoice"), "payment_method"),
            ("delivery", DeliveryMethod.objects.get(code="pickup"), "delivery_method"),
        ):
            option = f'name="{field}" value="{record.code}"'
            self.set_visibility(kind, record, "hide", "hidden")
            self.assertFalse(record.is_active)
            if kind == "payment":
                self.assertNotContains(self.guest.get(reverse("home")), option)
            else:
                self.assertContains(self.guest.get(reverse("home")), f"{option} disabled")
            self.set_visibility(kind, record, "show", "published")
            self.assertTrue(record.is_active)
            expected = f"{option} required" if kind == "payment" else f"{option} required checked"
            self.assertContains(self.guest.get(reverse("home")), expected)

    def test_errors_and_legal_permission(self):
        legal = PageContent.objects.get(page="privacy")
        staff = get_user_model().objects.create_user("publication-staff", is_staff=True)
        from django.contrib.auth.models import Permission

        staff.user_permissions.add(*Permission.objects.filter(
            codename__in=["access_management_pages", "access_management_categories"],
            content_type__app_label="store",
        ))
        self.client.force_login(staff)
        headers = {"Accept": "application/json"}
        response = self.client.post(reverse("management_record_visibility", args=["page", legal.pk]),
                                    {"workspace_visibility": "hide"}, headers=headers)
        self.assertEqual(response.status_code, 403)
        url = reverse("management_record_visibility", args=["category", self.category.pk])
        self.assertEqual(self.client.post(url, {"workspace_visibility": "invalid"}, headers=headers).status_code, 400)
        missing = reverse("management_record_visibility", args=["category", 999999])
        self.assertEqual(self.client.post(missing, {"workspace_visibility": "show"}, headers=headers).status_code, 404)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(staff)
        rejected = strict.post(url, {"workspace_visibility": "hide"}, headers=headers)
        self.assertEqual(rejected.status_code, 403)
        self.assertIn("error", rejected.json())
        self.category.refresh_from_db()
        self.assertTrue(self.category.is_active)
