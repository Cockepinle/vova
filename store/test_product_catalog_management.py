from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .models import Category, Product


class ProductCatalogManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_user("catalog-staff", is_staff=True)
        cls.customer = get_user_model().objects.create_user("catalog-customer")
        cls.parent = Category.objects.create(name="Упаковка")
        cls.child = Category.objects.create(name="Бумага", parent=cls.parent)
        cls.product = Product.objects.create(category=cls.child, name="Пакет бумажный", price=10)

    def setUp(self):
        self.client.force_login(self.staff)
        self.catalog_url = reverse("management_products")
        self.edit_url = reverse("management_product_edit", args=[self.product.pk])
        self.bulk_url = reverse("management_product_bulk")

    def product_data(self, **changes):
        return {
            "category": self.child.pk,
            "name": self.product.name,
            "price": "10",
            "unit": "шт.",
            "min_quantity": "1",
            "stock_quantity": "0",
            "availability": Product.AVAILABILITY_IN_STOCK,
            "status": Product.STATUS_DRAFT,
            **changes,
        }

    def test_catalog_fragment_keeps_filters_and_counts_after_move(self):
        filters = {"q": "Пакет & +", "category": self.child.pk, "sort": "-price", "per_page": "25"}
        initial = self.client.get(self.catalog_url, filters)
        self.assertContains(initial, "q=%D0%9F%D0%B0%D0%BA%D0%B5%D1%82+%26+%2B")
        self.assertTrue(initial.context["category_roots"][0].catalog_open)

        filters["q"] = "Пакет"
        fragment = self.client.get(self.catalog_url, {**filters, "fragment": "1"})
        self.assertContains(fragment, f'data-product-row="{self.product.pk}"')
        self.assertNotContains(fragment, "mgmt-shell")
        self.assertEqual(fragment.context["per_page"], 25)
        self.assertEqual(fragment.context["all_count"], 1)
        self.assertEqual(fragment.context["uncategorized_count"], 0)
        self.assertEqual(fragment.context["category_roots"][0].catalog_children[0].catalog_count, 1)

        saved = self.client.post(self.edit_url + "?editor=modal", self.product_data(category=self.parent.pk))
        self.assertRedirects(saved, self.edit_url + "?editor=modal&saved=1")
        fragment = self.client.get(self.catalog_url, {**filters, "fragment": "1"})
        self.assertNotContains(fragment, f'data-product-row="{self.product.pk}"')
        root = fragment.context["category_roots"][0]
        self.assertEqual(root.catalog_count, 1)
        self.assertEqual(root.catalog_children[0].catalog_count, 0)
        fragment = self.client.get(self.catalog_url, {**filters, "category": self.parent.pk, "fragment": "1"})
        self.assertContains(fragment, f'data-product-row="{self.product.pk}"', count=1)
        uncategorized = self.client.get(self.catalog_url, {"category": "none", "fragment": "1"})
        self.assertNotContains(uncategorized, "data-product-row")
        self.assertEqual(uncategorized.context["page"].paginator.count, 0)

    def test_modal_form_validates_and_keeps_regular_route(self):
        self.assertNotContains(self.client.get(self.edit_url), "data-embedded-editor")
        modal = self.edit_url + "?editor=modal"
        response = self.client.get(modal)
        self.assertEqual(response.headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertContains(response, "data-embedded-editor")
        invalid = self.client.post(modal, self.product_data(name="", stock_quantity=42))
        self.assertContains(invalid, 'data-bound="1"')
        self.assertContains(invalid, "errorlist")
        self.assertContains(invalid, 'value="42"')
        self.assertNotContains(invalid, "data-embedded-saved")
        self.product.refresh_from_db()
        self.assertNotEqual(self.product.stock_quantity, 42)
        saved = self.client.post(modal, self.product_data(stock_quantity=42), follow=True)
        self.assertContains(saved, "data-embedded-saved")
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 42)

    def test_new_product_uses_same_modal_and_appears_in_category(self):
        created = self.client.post(reverse("management_product_new") + "?editor=modal",
                                   self.product_data(name="Новая коробка"), follow=True)
        product = Product.objects.get(name="Новая коробка")
        self.assertContains(created, "data-embedded-saved")
        self.assertContains(created, f'data-product-id="{product.pk}"')
        page = self.client.get(self.catalog_url, {"category": self.child.pk, "fragment": "1"})
        self.assertContains(page, f'data-product-row="{product.pk}"', count=1)

    def test_publication_requires_staff_and_csrf_and_updates_filtered_rows(self):
        self.product.status = Product.STATUS_DRAFT
        self.product.save(update_fields=["status"])
        data = {"action": "toggle_publication", "ids": self.product.pk}
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(self.edit_url + "?editor=modal").status_code, 302)
        self.assertEqual(self.client.post(self.bulk_url, data).status_code, 302)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.staff)
        self.assertEqual(strict.post(self.bulk_url, data).status_code, 403)
        strict.get(self.catalog_url)
        token = strict.cookies["csrftoken"].value
        response = strict.post(self.bulk_url, data, headers={"X-CSRFToken": token})
        self.assertEqual(response.json()["status"], Product.STATUS_PUBLISHED)
        filters = {"status": "published", "fragment": "1"}
        self.assertContains(strict.get(self.catalog_url, filters), f'data-product-row="{self.product.pk}"')
        response = strict.post(self.bulk_url, data, headers={"X-CSRFToken": token})
        self.assertEqual(response.json()["status"], Product.STATUS_DRAFT)
        self.assertNotContains(strict.get(self.catalog_url, filters), f'data-product-row="{self.product.pk}"')
