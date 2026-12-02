from django.conf import settings
from django.db import migrations


PERMISSIONS = [
    ("access_management_products", "Доступ к разделу «Товары»"),
    ("access_management_categories", "Доступ к разделу «Категории»"),
    ("access_management_variants", "Доступ к разделу «Модификации»"),
    ("access_management_promotions", "Доступ к разделу «Акции»"),
    ("access_management_customers", "Доступ к разделу «Покупатели»"),
    ("access_management_orders", "Доступ к разделу «Заказы»"),
    ("access_management_requests", "Доступ к разделу «Запросы КП»"),
    ("access_management_settings", "Доступ к разделу «Настройки сайта и оформление»"),
    ("access_management_pages", "Доступ к разделу «Страницы, баннеры и блоки»"),
    ("access_management_media", "Доступ к разделу «Медиатека»"),
    ("access_management_employees", "Доступ к разделу «Сотрудники на сайте»"),
    ("access_management_fields", "Доступ к разделу «Поля товаров»"),
    ("access_management_payment_methods", "Доступ к разделу «Оплата»"),
    ("access_management_delivery_methods", "Доступ к разделу «Доставка»"),
    ("access_management_users", "Доступ к разделу «Управление пользователями»"),
]


def preserve_staff_access(apps, schema_editor):
    database = schema_editor.connection.alias
    content_types = apps.get_model("contenttypes", "ContentType").objects.using(database)
    permissions = apps.get_model("auth", "Permission").objects.using(database)
    users = apps.get_model(settings.AUTH_USER_MODEL).objects.using(database)
    content_type, _ = content_types.get_or_create(app_label="store", model="adminloginattempt")
    previously_created = permissions.filter(
        content_type=content_type, codename__in=[code for code, _ in PERMISSIONS],
    ).count() == len(PERMISSIONS)
    existing_section_permissions = []
    for codename, label in PERMISSIONS:
        permission, _ = permissions.get_or_create(
            content_type=content_type, codename=codename, defaults={"name": label},
        )
        if codename != "access_management_users":
            existing_section_permissions.append(permission)
    # A rollback leaves assignments intact. Reapplying must not restore revoked grants.
    if not previously_created:
        for user in users.filter(is_staff=True, is_superuser=False).iterator():
            user.user_permissions.add(*existing_section_permissions)


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0048_seed_legal_documents"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="adminloginattempt",
            options={
                "ordering": ["-created_at"],
                "permissions": PERMISSIONS,
                "verbose_name": "Попытка входа в админку",
                "verbose_name_plural": "Журнал входов в админку",
            },
        ),
        migrations.RunPython(preserve_staff_access, migrations.RunPython.noop),
    ]
