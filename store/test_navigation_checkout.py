from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import CartItem, Category, Order, PageContent, Product


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class NavigationAndCheckoutTests(TestCase):
    def test_category_grid_is_separate_and_reuses_visible_tree(self):
        category = Category.objects.create(name="Канцтовары", image_url="https://example.test/category.png")
        child = Category.objects.create(name="Ручки", parent=category)
        archive = Category.objects.create(name="Архив")
        Category.objects.create(name="Папки архива", parent=archive)
        Category.objects.create(name="Скрытая категория", is_active=False)
        product = Product.objects.create(name="Синяя ручка", category=child, price=15,
                                         status=Product.STATUS_PUBLISHED)
        catalog_categories = reverse("catalog_categories")
        response = self.client.get(catalog_categories)
        self.assertEqual([item["name"] for item in response.context["categories"]], [category.name, child.name])
        self.assertContains(response, 'class="catalog-all-categories"')
        self.assertContains(response, 'src="https://example.test/category.png"')
        self.assertContains(response, 'store/images/no-photo.svg')
        self.assertNotContains(response, 'class="catalog-card ')
        self.assertContains(self.client.get(reverse("catalog")), product.name)
        self.assertContains(self.client.get(reverse("catalog"), {"category": child.slug}), product.name)
        home = self.client.get(reverse("home"))
        self.assertContains(home, f'class="primary-cta" href="{catalog_categories}"')
        self.assertContains(home, "<h2>Категории</h2>")

    def test_checkout_validation_and_replay_keep_exact_quantity_and_one_order(self):
        customer = get_user_model().objects.create_user("checkout-next", email="buyer@example.test")
        self.client.force_login(customer)
        category = Category.objects.create(name="Товары")
        product = Product.objects.create(name="Товар", category=category, price=2, status=Product.STATUS_PUBLISHED)
        CartItem.objects.create(user=customer, product=product, quantity=15000)
        draft = self.client.post(reverse("start_checkout"), {}, content_type="application/json").json()
        payload = {"full_name": "Покупатель", "phone": "+79990000000", "email": customer.email,
                   "payment_method": "invoice", "company": "ООО Тест", "company_inn": "7701234567", "checkout_order_id": draft["checkout_order_id"]}
        checkout = reverse("checkout_order")
        invalid = self.client.post(checkout, {**payload, "phone": ""}, content_type="application/json")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(Order.objects.get(user=customer).status, Order.STATUS_CHECKOUT_STARTED)
        self.assertEqual(CartItem.objects.get(user=customer).quantity, 15000)
        for _ in range(2):
            confirmed = self.client.post(checkout, payload, content_type="application/json")
            self.assertEqual(confirmed.status_code, 200, confirmed.content)
            self.assertTrue(confirmed.json()["ok"])
            self.assertEqual(confirmed.json()["cart"]["count"], 0)
        order = Order.objects.get(user=customer)
        self.assertEqual(order.items.get().quantity, 15000)
        self.assertEqual(order.payments.count(), 1)

    def test_home_system_copy_publishes_independently(self):
        staff = get_user_model().objects.create_superuser("home-editor")
        self.client.force_login(staff)
        home = PageContent.objects.get(page="home")
        home.is_visible = True
        home.save(update_fields=["is_visible"])
        editor = reverse("management_page_blocks", args=[home.pk])
        self.assertContains(self.client.get(editor), "Нижний баннер главной страницы")

        def save(action, block, **fields):
            home.refresh_from_db()
            response = self.client.post(editor, {
                "version": home.updated_at.isoformat(), "action": action, "block": block, **fields,
            })
            self.assertEqual(response.status_code, 302)
            home.refresh_from_db()

        save("edit", "home-categories", **{"content-text": "Наш ассортимент"})
        save("save_block", "home-footer-banner", **{
            "content-text": "Подберём товар", "content-description": "Описание баннера",
        })
        page = self.client.get(reverse("home"))
        self.assertContains(page, "Подберём товар")
        self.assertContains(page, "Описание баннера")
        self.assertContains(page, "Запросить расчет")
        self.assertContains(page, 'href="/contacts/#request-form"')
        self.assertNotContains(page, "Наш ассортимент")
        preview = self.client.get(reverse("home"), {"preview_builder": "1"})
        self.assertContains(preview, "Наш ассортимент")
        save("edit", "home-footer-banner", **{"content-text": "Новая версия"})
        self.assertNotContains(self.client.get(reverse("home")), "Новая версия")
        save("publish", "")
        self.assertContains(self.client.get(reverse("home")), "Наш ассортимент")
        self.assertContains(self.client.get(reverse("home")), "Новая версия")
        banner = home.published_design["home_sections"]["home-footer-banner"]
        self.assertNotIn("styles", banner)
        self.assertEqual(home.published_structure, [])
        save("save_block", "home-footer-banner", **{"section-visibility": "1", "section-hidden": "on"})
        self.assertContains(self.client.get(reverse("home")), "Новая версия")
        self.client.logout()
        self.assertContains(self.client.get(reverse("home"), {"preview_builder": "1"}), "Новая версия")
