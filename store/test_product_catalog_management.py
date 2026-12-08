from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse

from .models import Category, Product


class ProductCatalogManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_user("catalog-staff", is_staff=True, is_superuser=True)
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

    def test_bulk_category_changes_only_the_category_and_updates_filtered_list(self):
        destination = Category.objects.create(name="Плотная бумага", parent=Category.objects.create(name="Другой раздел"))
        other = Product.objects.create(category=self.child, name="Коробка", price=16, stock_quantity=7)
        ids = [self.product.pk, other.pk]
        products = Product.objects.filter(pk__in=ids).order_by("pk")
        before = list(products.values())
        self.assertContains(self.client.get(self.catalog_url), destination.parent.name + " / " + destination.name)
        response = self.client.post(self.bulk_url, {
            "action": "change_category", "ids": ids, "category_id": destination.pk,
        }, follow=True)
        self.assertContains(response, "Изменено товаров: 2 из 2")
        self.assertEqual(list(products.values()), [{**row, "category_id": destination.pk} for row in before])
        self.assertNotContains(self.client.get(self.catalog_url, {"category": self.child.pk}), self.product.name)
        self.assertContains(self.client.get(self.catalog_url, {"category": destination.pk}), self.product.name)

    def test_bulk_category_validates_ids_and_rolls_back_on_error(self):
        other = Product.objects.create(category=self.child, name="Коробка", price=16)
        ids = [self.product.pk, other.pk]
        data = {"action": "change_category", "ids": ids, "category_id": self.parent.pk}
        for invalid in (
            {"ids": []}, {"ids": [self.product.pk, "not-an-id"]},
            {"ids": [self.product.pk, 999999]}, {"ids": [self.product.pk] * 2},
            {"category_id": 999999}, {"category_id": "9223372036854775808"},
        ):
            with self.subTest(invalid=invalid):
                response = self.client.post(self.bulk_url, {**data, **invalid}, follow=True)
                self.assertContains(response, "mgmt-message error")
                self.assertEqual(Product.objects.filter(pk__in=ids, category=self.child).count(), 2)

        from .cms.products import log_change

        def fail_second_audit(request, product, *args):
            if product.pk == other.pk:
                raise IntegrityError("audit failure")
            return log_change(request, product, *args)

        with patch("store.cms.products.log_change", side_effect=fail_second_audit), self.assertLogs("store.cms.products", "ERROR"):
            response = self.client.post(self.bulk_url, data, follow=True)
        self.assertContains(response, "Не удалось изменить категории товаров")
        self.assertEqual(Product.objects.filter(pk__in=ids, category=self.child).count(), 2)
        self.assertFalse(LogEntry.objects.filter(user=self.staff).exists())
        self.client.post(self.bulk_url, data)
        self.assertEqual(LogEntry.objects.filter(user=self.staff).count(), 2)

        restricted = get_user_model().objects.create_user("restricted-catalog-staff", is_staff=True)
        self.client.force_login(restricted)
        self.assertEqual(self.client.post(self.bulk_url, data).status_code, 403)

    def test_load_more_fragment_respects_filters_and_sort_order(self):
        for index in range(24):
            Product.objects.create(category=self.child, name=f"Пакет новый {index:02}", price=index + 20,
                                   status=Product.STATUS_PUBLISHED)
        filters = {"q": "Пакет", "status": "published", "category": self.child.pk, "sort": "-price"}
        seen = []
        for number in (1, 2, 3):
            response = self.client.get(self.catalog_url, {**filters, "page": number, "fragment": "1"})
            self.assertContains(response, "Показать еще", count=int(number < 3))
            self.assertContains(response, 'data-total="24"')
            self.assertEqual(response.context["page"].number, number)
            seen.extend(item.price for item in response.context["page"])
        self.assertEqual(seen, list(range(43, 19, -1)))
