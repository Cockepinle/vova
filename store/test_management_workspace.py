from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .models import Category, PaymentMethod, Product, Promotion


class ManagementWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.staff = users.create_user("workspace-staff", is_staff=True, is_superuser=True)
        cls.customer = users.create_user("workspace-customer")
        cls.parent = Category.objects.create(name="Parent")
        cls.child = Category.objects.create(name="Child", parent=cls.parent)
        cls.product = Product.objects.create(name="Box", price=10, category=cls.child)

    def setUp(self):
        self.client.force_login(self.staff)

    def test_category_modal_keeps_validation_and_product_links(self):
        url = reverse("management_category_edit", args=[self.parent.pk])
        modal = url + "?editor=modal"
        self.assertContains(self.client.get(modal), "data-management-embedded")
        self.assertNotContains(self.client.get(url), "data-management-embedded")
        response = self.client.post(modal, {"name": "Parent", "parent": self.child.pk, "is_active": "on"})
        self.assertContains(response, "errorlist")
        self.assertNotContains(response, "data-management-saved")
        self.parent.refresh_from_db()
        self.assertIsNone(self.parent.parent_id)
        self.product.refresh_from_db()
        self.assertEqual(self.product.category_id, self.child.pk)
        response = self.client.post(modal, {"name": "Renamed", "is_active": "on"}, follow=True)
        self.assertContains(response, "data-management-saved")
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")

    def test_visibility_is_post_only_staff_only_and_csrf_protected(self):
        url = reverse("management_record_visibility", args=["category", self.parent.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.staff)
        self.assertEqual(strict.post(url, {"workspace_visibility": "hide"}).status_code, 403)
        strict.get(reverse("management_categories"))
        token = strict.cookies["csrftoken"].value
        response = strict.post(url, {"workspace_visibility": "hide"}, headers={"X-CSRFToken": token})
        self.assertRedirects(response, reverse("management_categories"))
        self.parent.refresh_from_db()
        self.assertFalse(self.parent.is_active)
        self.product.refresh_from_db()
        self.assertEqual(self.product.category_id, self.child.pk)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.post(url, {"workspace_visibility": "show"}).status_code, 302)
        self.parent.refresh_from_db()
        self.assertFalse(self.parent.is_active)

    def test_create_payment_and_promotion_return_to_the_saved_editor(self):
        url = reverse("management_payment_method_new") + "?editor=modal"
        response = self.client.post(url, {
            "name": "Invoice", "code": "new-invoice", "kind": PaymentMethod.KIND_INVOICE, "sort_order": 0,
        }, follow=True)
        method = PaymentMethod.objects.get(code="new-invoice")
        self.assertContains(response, "data-management-saved")
        self.assertEqual(response.request["PATH_INFO"], reverse("management_payment_method_edit", args=[method.pk]))
        response = self.client.post(reverse("management_promotion_new") + "?editor=modal", {
            "title": "Campaign", "products": [self.product.pk], "is_active": "on", "sort_order": 0,
        }, follow=True)
        self.assertContains(response, "data-management-saved")
        self.assertEqual(Promotion.objects.get(title="Campaign").products.get(), self.product)
