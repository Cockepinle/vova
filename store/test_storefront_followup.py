from decimal import Decimal
from email.header import decode_header, make_header
from email.utils import parseaddr

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import CartItem, Category, FavoriteItem, Order, Product, VariantGroup


class StorefrontFollowupTests(TestCase):
    def test_cart_counts_lines_for_sessions_and_accounts(self):
        category = Category.objects.create(name="Коробки")
        variant_group = VariantGroup.objects.create(name="Размеры")
        products = [
            Product.objects.create(category=category, variant_group=variant_group, name=f"Короб {index}",
                                   price=Decimal("3.00"), status=Product.STATUS_PUBLISHED,
                                   min_quantity=10, quantity_step=5)
            for index in range(4)
        ]
        user = get_user_model().objects.create_user("cart-buyer")
        for user_type in ("guest", "customer"):
            with self.subTest(user_type=user_type):
                if user_type == "customer":
                    self.client.force_login(user)
                for index, product in enumerate(products, start=1):
                    cart = self.client.post(reverse("add_to_cart"), {
                        "product_id": product.pk, "quantity": 15000,
                    }, content_type="application/json").json()
                    self.assertEqual(cart["count"], index)
                self.assertEqual(cart["total_quantity"], 60000)
                self.assertEqual(cart["total"], "180000.00")
                self.assertContains(self.client.get(reverse("home")), 'id="cart-count">4</span>')
                for amount, expected in ((15001, 15005), (7, 10)):
                    cart = self.client.post(reverse("update_cart"), {
                        "product_id": products[0].pk, "quantity": amount,
                    }, content_type="application/json").json()
                    self.assertEqual(cart["count"], 4)
                    self.assertEqual(cart["total_quantity"], 45000 + expected)
                    self.assertEqual(Decimal(cart["total"]), 3 * (45000 + expected))
                cart = self.client.post(reverse("update_cart"), {
                    "product_id": products[0].pk, "quantity": 0,
                }, content_type="application/json").json()
                self.assertEqual((cart["count"], cart["total_quantity"]), (3, 45000))
                cart = self.client.post(reverse("clear_cart")).json()
                self.assertEqual((cart["count"], cart["total_quantity"], cart["items"]), (0, 0, []))

    def test_home_grid_reads_current_visible_categories_in_catalog_order(self):
        second = Category.objects.create(name="Вторая", sort_order=20)
        first = Category.objects.create(name="Первая", sort_order=10)
        child = Category.objects.create(name="Подкатегория", parent=first)
        archive = Category.objects.create(name="Архив")
        hidden = Category.objects.create(name="Скрытая", is_active=False)
        response = self.client.get(reverse("home"))
        self.assertEqual([item["name"] for item in response.context["categories"] if item["parent_id"] is None], [first.name, second.name])
        self.assertNotContains(response, "quick-category-list")
        self.assertContains(response, 'class="category-placeholder"')
        self.assertIn(child.slug, [item["slug"] for item in response.context["categories"]])
        for category in (archive, hidden):
            self.assertFalse(any(item["slug"] == category.slug for item in response.context["categories"]))
        staff = get_user_model().objects.create_superuser("category-admin")
        self.client.force_login(staff)
        saved = self.client.post(reverse("management_category_edit", args=[first.pk]), {
            "name": "Переименованная", "slug": first.slug, "sort_order": 10, "is_active": "on",
        })
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(self.client.get(reverse("home")).context["categories"][0]["name"], "Переименованная")

    def test_product_name_and_exact_stock_use_current_data_with_separate_seo_title(self):
        category = Category.objects.create(name="Упаковка")
        product = Product.objects.create(category=category, name="Горокороб 400*300*200 Т23",
                                         h1="Коробка", seo_title="Заказать упаковку", price=10,
                                         stock_quantity=500, status=Product.STATUS_PUBLISHED)
        detail = reverse("product_detail", args=[product.slug])
        self.assertContains(self.client.get(reverse("catalog")), product.name)
        response = self.client.get(detail)
        self.assertContains(response, f"<h1>{product.name}</h1>", count=1)
        self.assertNotContains(response, "<h1>Коробка</h1>")
        self.assertContains(response, "<title>Заказать упаковку</title>")
        self.assertContains(response, "В наличии: 500", count=1)
        buyer = get_user_model().objects.create_user("product-name-buyer")
        self.client.force_login(buyer)
        CartItem.objects.create(user=buyer, product=product, quantity=15000)
        FavoriteItem.objects.create(user=buyer, product=product)
        product.name = "Горокороб новое название"
        product.save(update_fields=["name"])
        self.assertContains(self.client.get(detail), f"<h1>{product.name}</h1>", count=1)
        search = self.client.get(reverse("catalog"), {"q": "новое название"})
        self.assertContains(search, product.name)
        self.assertEqual(self.client.get(reverse("api_cart")).json()["items"][0]["name"], product.name)
        self.assertEqual(search.context["favorite_products"][0]["name"], product.name)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                       MANAGER_EMAIL="manager@example.test")
    def test_transactional_mail_uses_company_name_and_preserves_sender_address(self):
        get_user_model().objects.create_user("reset", email="reset@example.test")
        for route, payload in (
            ("account_register", {"email": "new@example.test", "password": "signup-password-42"}),
            ("account_password_reset", {"email": "reset@example.test"}),
        ):
            response = self.client.post(reverse(route), payload, content_type="application/json")
            self.assertEqual(response.status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            request = self.client.post(reverse("create_customer_request"), {
                "name": "Покупатель", "email": "buyer@example.test", "text": "КП на 15000 коробок",
            }, content_type="application/json")
        self.assertEqual(request.status_code, 200)
        self.assertIn("15000 коробок", mail.outbox[2].body)

        buyer = get_user_model().objects.get(username="reset")
        self.client.force_login(buyer)
        category = Category.objects.create(name="Для заказа")
        product = Product.objects.create(category=category, name="Короб для заказа", price=3,
                                         status=Product.STATUS_PUBLISHED)
        self.client.post(reverse("add_to_cart"), {
            "product_id": product.pk, "quantity": 15000,
        }, content_type="application/json")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("checkout_order"), {
                "full_name": "Покупатель", "phone": "+79990000000", "email": buyer.email,
                "payment_method": "invoice", "company": "ООО Тест", "company_inn": "7701234567",
            }, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        order = Order.objects.get(user=buyer)
        self.assertEqual(order.items.get().quantity, 15000)
        self.assertEqual(order.total, Decimal("45000.00"))
        self.assertIn("× 15000", mail.outbox[3].body)
        self.assertEqual(response.json()["cart"]["count"], 0)

        self.assertEqual(len(mail.outbox), 4)
        for message in mail.outbox:
            sender, address = parseaddr(message.from_email)
            self.assertEqual(str(make_header(decode_header(sender))), 'ООО "579"')
            self.assertTrue(address)
            self.assertNotIn("pakline", message.subject.casefold())
            self.assertNotIn("паклайн", message.body.casefold())
        self.assertTrue(all('ООО "579"' in message.subject for message in mail.outbox[:2]))
