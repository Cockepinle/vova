import json
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .cms.content import media_usage, update_builder_media_references
from .services.content_blocks import sanitize_builder_structure
from .test_media_uploads import image_file
from .models import BuilderRevision, PageContent, SiteMedia


class PageBuilderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_superuser(
            "builder-admin",
            "builder@example.test",
            "test-password",
        )

    def setUp(self):
        self.home, _ = PageContent.objects.get_or_create(
            page=PageContent.PAGE_HOME,
            defaults={"title": "Главная", "is_visible": True},
        )
        self.home.is_visible = True
        self.home.save(update_fields=["is_visible"])
        self.client.force_login(self.staff)

    def post_structure(self, structure, action="draft"):
        return self.client.post(
            reverse("management_page_builder_save", args=[self.home.pk]),
            data=json.dumps({"action": action, "structure": structure, "design": {}}),
            content_type="application/json",
        )

    def test_system_blocks_reject_structural_actions_and_forged_edits(self):
        editor = reverse("management_page_blocks", args=[self.home.pk])
        block = "home-hero-link"
        response = self.client.get(editor, {"block": block})
        self.assertContains(response, "Системные блоки")
        for control in ("content-url", "section-hidden", "visibility-fields", "delete"):
            self.assertNotContains(response, f'name="{control}"')
        version = self.home.updated_at.isoformat()
        for action, extra in [
            ("delete", {}), ("duplicate", {}), ("up", {}), ("move", {"destination": "0"}),
            ("add", {"kind": "heading"}),
            ("save_block", {"content-url": "https://example.test/other"}),
            ("save_block", {"section-visibility": "1", "section-hidden": "1"}),
            ("save_block", {"visibility-fields": "1", "hidden_mobile": "1"}),
        ]:
            with self.subTest(action=action, extra=extra):
                response = self.client.post(editor, {
                    "version": version, "action": action, "block": block, **extra,
                })
                self.assertEqual(response.status_code, 302)
                self.home.refresh_from_db()
                self.assertEqual(self.home.updated_at.isoformat(), version)
        self.assertFalse(self.home.builder_revisions.exists())
        self.assertContains(self.client.get(reverse("home")), 'href="/contacts/#request-form"')

    def test_existing_blocks_reject_structural_actions_and_protected_fields(self):
        heading = {"id": "copy", "type": "heading", "content": {"text": "До правки", "level": "h2"}}
        button = {"id": "link", "type": "button", "content": {"text": "Каталог", "url": "/catalog/"}}
        self.home.published_structure = [{"id": "section", "type": "section", "children": [heading, button]}]
        self.home.save()
        editor = reverse("management_page_blocks", args=[self.home.pk])
        version = self.home.updated_at.isoformat()
        form = self.client.get(editor, {"block": "0.0"})
        for label in ("Добавить блок", "Дублировать", "Переместить", "Вложенный блок"):
            self.assertNotContains(form, label)
        for field in ("content-level", "content-url", "visibility-fields", "style-padding", "style-opacity"):
            self.assertNotContains(form, f'name="{field}"')
        for action in ("add", "delete", "duplicate", "move", "up", "down"):
            self.client.post(editor, {"version": version, "action": action, "block": "0.0"})
        for block, data in (
            ("0.0", {"content-level": "h3"}), ("0.0", {"visibility-fields": "1"}),
            ("0.0", {"style-opacity": "0"}), ("0.0", {"style-margin": "15rem"}),
            ("0.1", {"content-url": "/wrong/"}), ("0.1", {"content-text": "Подмена"}),
        ):
            self.client.post(editor, {"version": version, "action": "save_block", "block": block, **data})
        self.home.refresh_from_db()
        self.assertEqual(self.home.updated_at.isoformat(), version)
        self.assertFalse(self.home.builder_revisions.exists())
        self.assertEqual(self.home.published_structure[0]["children"], [heading, button])

    def test_publishing_system_banner_text_keeps_published_button_label(self):
        key = "home-footer-banner"
        self.home.published_design = {"home_sections": {key: {"content": {"button": "Исходная кнопка"}}}}
        self.home.draft_design = {"home_sections": {key: {"content": {"button": "Старая правка кнопки"}}}}
        self.home.save()
        editor = reverse("management_page_blocks", args=[self.home.pk])
        self.assertNotContains(self.client.get(editor, {"block": key}), 'name="content-button"')
        self.client.post(editor, {
            "version": self.home.updated_at.isoformat(), "action": "save_block", "block": key,
            "content-text": "Обновлённый баннер",
        })
        self.home.refresh_from_db()
        self.assertEqual(self.home.published_design["home_sections"][key]["content"]["button"], "Исходная кнопка")
        self.assertEqual(self.home.draft_design["home_sections"][key]["content"]["button"], "Старая правка кнопки")
        self.assertContains(self.client.get(reverse("home")), "Обновлённый баннер")

    def test_modal_preview_combines_saved_draft_and_form_without_writes(self):
        self.home.draft_structure = [{"type": "text", "content": {"text": "Ранее сохранённый черновик"}}]
        self.home.save(update_fields=["draft_structure"])
        self.home.refresh_from_db()
        endpoint = reverse("management_page_blocks_preview", args=[self.home.pk])
        version = self.home.updated_at.isoformat()
        revisions = self.home.builder_revisions.count()
        data = {"version": version, "block": "home-categories", "content-text": "Несохранённый заголовок"}
        response = self.client.post(endpoint, data)
        self.assertContains(response, "<h2>Несохранённый заголовок</h2>")
        self.assertContains(response, "Ранее сохранённый черновик")
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
        self.assertIn("no-store", response["Cache-Control"])
        self.home.refresh_from_db()
        self.assertEqual(self.home.updated_at.isoformat(), version)
        self.assertEqual(self.home.builder_revisions.count(), revisions)
        self.assertNotContains(self.client.get(reverse("home")), "Несохранённый заголовок")
        self.assertNotContains(self.client.get(reverse("home"), {"preview_builder": "1"}), "Несохранённый заголовок")
        self.assertEqual(self.client.post(endpoint, {**data, "content-url": "/wrong/"}).status_code, 400)
        self.assertEqual(self.client.post(endpoint, {**data, "version": "outdated"}).status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.post(endpoint, data).status_code, 302)

    def test_legacy_bulk_save_rejects_replacement_in_draft_and_publication(self):
        self.home.published_structure = [{"id": "public", "type": "text", "content": {"text": "Исходный блок"}}]
        self.home.save()
        version = self.home.updated_at.isoformat()
        for action in ("draft", "publish"):
            response = self.post_structure([{"id": "replacement", "type": "text"}], action=action)
            self.assertEqual(response.status_code, 400)
        self.home.refresh_from_db()
        self.assertEqual(self.home.updated_at.isoformat(), version)
        self.assertEqual(self.home.published_structure[0]["id"], "public")
        self.assertEqual(self.home.draft_structure, [])
        self.assertFalse(self.home.builder_revisions.exists())

    def test_legacy_revisions_and_saved_content_cannot_override_store_structure(self):
        legacy_design = {
            "append_to_page": False,
            "home_sections": {
                "home-categories": {"hidden": True, "style_css": "display:none"},
                "home-hero-link": {
                    "content": {"url": "https://example.test/other"},
                    "responsive": {"hidden_mobile": True},
                },
            },
        }
        legacy_structure = [{
            "id": "account-drawer", "type": "html",
            "content": {"html": '<form><input name="ignored"></form><p>Старый блок</p>'},
            "style_css": "position:fixed;margin:-20rem",
        }]
        self.home.published_structure = legacy_structure
        self.home.published_design = legacy_design
        self.home.save()
        revision = BuilderRevision.objects.create(
            page=self.home, structure=legacy_structure, design=legacy_design, label="Old content",
        )
        editor = reverse("management_page_blocks", args=[self.home.pk])
        api = reverse("management_page_builder_restore", args=[self.home.pk, revision.pk])
        for restore_url in (None, editor, api):
            if restore_url:
                self.home.refresh_from_db()
                data = {"version": self.home.updated_at.isoformat()}
                if restore_url == editor:
                    data.update(action="restore", revision=revision.pk)
                self.client.post(restore_url, data)
                self.home.refresh_from_db()
                self.client.post(editor, {"action": "publish", "version": self.home.updated_at.isoformat()})
            page = self.client.get(reverse("home"))
            self.assertNotContains(page, 'id="account-drawer"')
            self.assertContains(page, 'id="catalog"', count=1)
            self.assertContains(page, 'href="/contacts/#request-form"')
            self.assertContains(page, "Старый блок")
            for unsafe in ("ignored", "margin:-20rem", "example.test/other", "data-home-hidden"):
                self.assertNotContains(page, unsafe)

    def test_store_page_templates_keep_standard_content_with_legacy_builder_design(self):
        for key, route in (("home", "home"), ("catalog", "catalog"),
                           ("contacts", "contacts"), ("promotions", "promotions")):
            with self.subTest(page=key):
                PageContent.objects.update_or_create(page=key, defaults={
                    "is_visible": True, "published_design": {"append_to_page": False},
                    "published_structure": [{"type": "heading", "content": {"text": "Дополнение"}}],
                })
                markup = self.client.get(reverse(route)).content.decode()
                self.assertEqual(markup.count('data-content-slot="supplemental"'), 1)
                self.assertLess(markup.index("</main>"), markup.index("Дополнение"))
                for marker in ('class="main-nav"', 'id="cart-drawer"'):
                    self.assertEqual(markup.count(marker), 1)
                self.assertNotIn('id="account-drawer"', markup)

    def test_html_and_links_are_sanitized_before_storage_and_rendering(self):
        structure = sanitize_builder_structure(
            [
                {
                    "id": "unsafe",
                    "type": "html",
                    "content": {
                        "html": (
                            '<p onclick="run()">Safe <script>alert(1)</script></p>'
                            '<a href="javascript:alert(1)">link</a>'
                            '<a href="https://example.test/">external</a>'
                        )
                    },
                },
                {
                    "id": "unsafe-link",
                    "type": "button",
                    "content": {"url": "javascript:alert(1)", "text": "Click"},
                },
            ]
        )
        rendered_html = structure[0]["content"]["html"]
        self.assertNotIn("<script", rendered_html)
        self.assertNotIn("onclick", rendered_html)
        self.assertNotIn("javascript:", rendered_html)
        self.assertIn('href="https://example.test/"', rendered_html)
        self.assertEqual(structure[1]["content"]["url"], "")

        duplicate_ids = sanitize_builder_structure(
            [
                {"id": "same", "type": "section", "children": [
                    {"id": "same", "type": "heading", "content": {"text": "Вложенный"}}
                ]},
                {"id": "same", "type": "text", "content": {"text": "Второй"}},
            ]
        )
        self.assertEqual(
            [duplicate_ids[0]["id"], duplicate_ids[0]["children"][0]["id"], duplicate_ids[1]["id"]],
            ["same", "same-1", "same-2"],
        )
        self.assertEqual(
            len(sanitize_builder_structure([{"type": "text"}] * 400)),
            300,
        )

    def test_draft_does_not_change_public_page_until_publish(self):
        self.home.published_structure = [
            {"id": "homepage-title", "type": "heading", "content": {"text": "Исходный заголовок", "level": "h2"}}
        ]
        self.home.save()
        editor = reverse("management_page_blocks", args=[self.home.pk])
        self.client.post(editor, {
            "version": self.home.updated_at.isoformat(), "action": "edit", "block": "0",
            "content-text": "Черновой заголовок",
        })
        self.home.refresh_from_db()
        self.assertEqual(self.home.published_structure[0]["content"]["text"], "Исходный заголовок")
        self.assertEqual(self.home.draft_structure[0]["content"]["text"], "Черновой заголовок")
        self.assertNotContains(self.client.get(reverse("home")), "Черновой заголовок")
        self.client.post(editor, {"version": self.home.updated_at.isoformat(), "action": "publish"})
        self.home.refresh_from_db()
        self.assertEqual(self.home.published_structure[0]["content"], {"text": "Черновой заголовок", "level": "h2"})
        self.assertContains(self.client.get(reverse("home")), "Черновой заголовок")
        self.assertContains(self.client.get(reverse("home")), "<h2>Категории</h2>")

    def test_hidden_custom_page_can_preview_draft_only_for_staff(self):
        page = PageContent.objects.create(
            page="custom-preview",
            is_custom=True,
            slug="builder-preview",
            title="Скрытая страница",
            is_visible=False,
            draft_structure=[
                {
                    "id": "preview-title",
                    "type": "heading",
                    "content": {"text": "Только в предпросмотре"},
                }
            ],
        )
        preview_url = reverse("custom_page", args=[page.slug])
        self.assertEqual(self.client.get(preview_url).status_code, 404)
        response = self.client.get(preview_url, {"preview": "1", "preview_builder": "1"})
        self.assertContains(response, "Только в предпросмотре")

        self.client.logout()
        self.assertEqual(
            self.client.get(preview_url, {"preview": "1", "preview_builder": "1"}).status_code,
            404,
        )

    def test_unknown_save_action_is_rejected(self):
        response = self.post_structure([], action="delete")
        self.assertEqual(response.status_code, 400)

    def test_explicitly_empty_draft_stays_empty_when_editor_reopens(self):
        self.home.draft_design = {"existing": True}
        self.home.save()
        old_url = reverse("management_page_builder", args=[self.home.pk])
        blocks_url = reverse("management_page_blocks", args=[self.home.pk])
        self.assertRedirects(self.client.get(old_url), blocks_url)
        self.assertContains(self.client.get(blocks_url), "Информационные блоки")
        self.home.refresh_from_db()
        self.assertEqual(self.home.draft_structure, [])

    def test_media_in_builder_is_protected_and_replacement_updates_its_url(self):
        media = SiteMedia.objects.create(
            title="Изображение конструктора",
            file="site_media/builder-image.jpg",
        )
        old_url = media.file.url
        self.home.draft_structure = [
            {
                "id": "image",
                "type": "image",
                "content": {
                    "url": old_url,
                    "media_id": media.pk,
                    "alt": "До замены",
                },
            }
        ]
        self.home.save(update_fields=["draft_structure"])

        self.assertTrue(any("Изображение блока страницы" in item for item in media_usage(media)))
        media.file = "site_media/builder-image-new.jpg"
        media.save(update_fields=["file"])
        update_builder_media_references(media, old_url)

        self.home.refresh_from_db()
        self.assertEqual(self.home.draft_structure[0]["content"]["url"], media.file.url)
        self.assertEqual(self.home.draft_structure[0]["content"]["alt"], media.alt)


    def test_structured_edit_publish_and_restore_preserve_nested_content_and_design(self):
        self.home.published_structure = [{
            "id": "group", "type": "section", "extra": {"legacy": [1, 2]},
            "children": [
                {"id": "text", "type": "text", "content": {"text": "До правки", "custom": ["keep"]}},
                {"id": "other", "type": "custom-legacy", "content": {"text": "Сохранённый блок"}},
            ],
        }]
        self.home.published_design = {"theme": {"original": True}}
        self.home.save()
        url = reverse("management_page_blocks", args=[self.home.pk])

        editor = self.client.get(url, {"block": "0.0"})
        self.assertContains(editor, "До правки")
        self.assertNotContains(editor, "page-builder.js")
        self.assertEqual(self.home.builder_revisions.count(), 0)
        initial_version = self.home.updated_at.isoformat()
        self.assertEqual(self.client.post(url, {
            "version": initial_version, "action": "edit", "block": "0.0",
            "content-text": "Новая редакция",
        }).status_code, 302)
        self.home.refresh_from_db()
        self.assertEqual(self.home.draft_structure[0]["children"][0]["content"]["custom"], ["keep"])
        self.assertEqual(self.home.draft_design, self.home.published_design)
        self.assertContains(self.client.get(reverse("home")), "До правки")
        self.assertContains(self.client.get(reverse("home"), {"preview_builder": "1"}), "Новая редакция")
        draft_revision = self.home.builder_revisions.get(label="Черновик")
        self.client.post(url, {"version": initial_version, "action": "publish"})
        self.assertContains(self.client.get(reverse("home")), "До правки")
        self.client.post(url, {"version": self.home.updated_at.isoformat(), "action": "publish"})
        self.home.refresh_from_db()
        self.assertEqual(self.home.published_structure[0]["extra"], {"legacy": [1, 2]})
        self.assertContains(self.client.get(reverse("home")), "Новая редакция")
        self.assertNotContains(self.client.get(reverse("home")), "Сохранённый блок")
        self.client.post(url, {
            "version": self.home.updated_at.isoformat(), "action": "delete", "block": "0.1",
        })
        self.home.refresh_from_db()
        self.assertEqual(len(self.home.draft_structure[0]["children"]), 2)
        self.client.post(url, {
            "version": self.home.updated_at.isoformat(), "action": "restore", "revision": draft_revision.pk,
        })
        self.home.refresh_from_db()
        self.assertEqual(self.home.draft_structure, self.home.published_structure)

    def test_structured_image_keeps_media_reference_after_publication(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=directory))
        media = SiteMedia.objects.create(title="Обложка", file=image_file("cover.png"))
        self.home.published_structure = [{"id": "cover", "type": "image", "content": {"alt": "Старая обложка"}}]
        self.home.save()
        url = reverse("management_page_blocks", args=[self.home.pk])
        response = self.client.post(url, {
            "version": self.home.updated_at.isoformat(), "action": "edit", "block": "0",
            "replace-image": media.pk, "content-alt": "Новая обложка",
        })
        self.assertEqual(response.status_code, 302)
        self.home.refresh_from_db()
        self.client.post(url, {"version": self.home.updated_at.isoformat(), "action": "publish"})
        self.home.refresh_from_db()
        self.assertEqual(self.home.published_structure[0]["content"]["media_id"], media.pk)
        self.assertContains(self.client.get(reverse("home")), media.file.url)
        self.assertContains(self.client.get(reverse("home")), "Новая обложка")

    def test_publishing_one_block_keeps_other_drafts_and_public_tree(self):
        published = [{"id": "group", "type": "section", "content": {"text": "Public parent"}, "children": [
            {"id": "first", "type": "heading", "content": {"text": "Public heading"}},
            {"id": "second", "type": "text", "content": {"text": "Public sibling"}},
        ]}]
        self.home.published_structure = published
        self.home.save()
        url = reverse("management_page_blocks", args=[self.home.pk])

        def save(action, block, **fields):
            self.home.refresh_from_db()
            return self.client.post(url, {"version": self.home.updated_at.isoformat(),
                                          "action": action, "block": block, **fields})

        save("edit", "0.1", **{"content-text": "Draft sibling"})
        save("move", "0.0", destination="")
        save("save_block", "0.0", **{"content-text": "New public heading", "style-font-size": "2rem"})
        self.home.refresh_from_db()
        self.assertEqual(len(self.home.published_structure), 1)
        first, second = self.home.published_structure[0]["children"]
        self.assertEqual(first["content"]["text"], "New public heading")
        self.assertEqual(first["styles"]["font-size"], "2rem")
        self.assertEqual(second["content"]["text"], "Public sibling")
        self.assertEqual(self.home.draft_structure[0]["children"][1]["content"]["text"], "Draft sibling")
        preview = self.client.get(reverse("home"), {"preview_builder": "1"})
        self.assertEqual(preview["X-Frame-Options"], "SAMEORIGIN")
        self.assertIn("no-store", preview["Cache-Control"])
        self.assertContains(preview, "Draft sibling")
        self.assertNotContains(self.client.get(reverse("home")), "Draft sibling")
        self.client.logout()
        preview = self.client.get(reverse("home"), {"preview_builder": "1"})
        self.assertNotEqual(preview["X-Frame-Options"], "SAMEORIGIN")
        self.assertNotContains(preview, "Draft sibling")
        self.assertEqual(self.client.post(url, {"action": "save_block"}).status_code, 302)

    def test_safe_style_limits_keep_existing_layout_css_and_visibility(self):
        self.home.published_structure = [{
            "id": "heading", "type": "heading", "style_css": "width:80%;padding:1em 2em",
            "responsive": {"hidden_tablet": True},
        }]
        self.home.save()
        editor = reverse("management_page_blocks", args=[self.home.pk])

        def save(**styles):
            return self.client.post(editor, {
                "version": self.home.updated_at.isoformat(), "action": "save_block", "block": "0", **styles,
            }, follow=True)

        for key, value in (("font-size", "10rem"), ("font-size", "0"), ("border-radius", "99px"),
                           ("color", "var(--injected)")):
            response = save(**{f"style-{key}": value})
            self.assertContains(response, "Проверьте параметр оформления")
            self.home.refresh_from_db()
            self.assertEqual(self.home.published_structure[0]["style_css"], "width:80%;padding:1em 2em")
        save(**{"style-font-size": "2rem", "style-font-weight": "700", "style-background-color": "#123456"})
        self.home.refresh_from_db()
        block = self.home.published_structure[0]
        self.assertIn("width:80%;padding:1em 2em", block["style_css"])
        self.assertEqual(block["responsive"], {"hidden_tablet": True})
        self.assertIn("font-size:2rem", block["style_css"])

    def test_history_and_publication_never_change_membership_order_or_links(self):
        public = [
            {"id": "heading", "type": "heading", "content": {"text": "На сайте", "level": "h2"}},
            {"id": "link", "type": "button", "content": {"text": "Каталог", "url": "/catalog/"}},
        ]
        self.home.published_structure = public
        self.home.draft_structure = [*public, {"id": "draft-only", "type": "text", "content": {"text": "Старый черновик"}}]
        self.home.save()
        revision = BuilderRevision.objects.create(page=self.home, label="Old", structure=[
            {"id": "section", "type": "section", "children": [
                {"id": "link", "type": "button", "content": {"text": "Подмена", "url": "/wrong/"}},
                {"id": "heading", "type": "heading", "content": {"text": "Из истории", "level": "h3"},
                 "responsive": {"hidden_mobile": True}},
                {"id": "new", "type": "text", "content": {"text": "Не добавлять"}},
            ]},
        ])
        editor = reverse("management_page_blocks", args=[self.home.pk])
        restore = reverse("management_page_builder_restore", args=[self.home.pk, revision.pk])
        self.assertEqual(self.client.post(restore, {"version": self.home.updated_at.isoformat()}).status_code, 200)
        self.home.refresh_from_db()
        self.assertEqual([block["id"] for block in self.home.draft_structure], ["heading", "link", "draft-only"])
        heading, button, draft_only = self.home.draft_structure
        self.assertEqual(heading["content"], {"text": "Из истории", "level": "h2"})
        self.assertNotIn("responsive", heading)
        self.assertEqual(button, public[1])
        self.assertEqual(draft_only["content"]["text"], "Старый черновик")
        self.client.post(editor, {"version": self.home.updated_at.isoformat(), "action": "save_block", "block": "2"})
        self.home.refresh_from_db()
        self.assertEqual(self.home.published_structure, public)
        self.client.post(editor, {"version": self.home.updated_at.isoformat(), "action": "publish"})
        self.home.refresh_from_db()
        self.assertEqual(self.home.published_structure, [heading, button])
        self.assertEqual(self.home.draft_structure[2], draft_only)

    def test_legal_draft_requires_both_permissions(self):
        from django.contrib.auth.models import Permission

        legal = PageContent.objects.get(page="privacy")
        legal.is_visible = True
        legal.draft_structure = [{"id": "legal-draft", "type": "heading", "content": {"text": "Draft legal text"}}]
        legal.save()
        url = reverse("document_page", args=["privacy"])
        editor = reverse("management_page_blocks", args=[legal.pk])
        user = get_user_model().objects.create_user("pages-only-builder", is_staff=True)
        from .access import SECTION_PERMISSIONS
        pages_app, pages_code = SECTION_PERMISSIONS["pages"].split(".")
        user.user_permissions.add(Permission.objects.get(content_type__app_label=pages_app, codename=pages_code))
        self.client.force_login(user)
        self.assertEqual(self.client.get(editor).status_code, 403)
        self.assertNotContains(self.client.get(url, {"preview_builder": "1"}), "Draft legal text")
        self.client.force_login(self.staff)
        preview = self.client.get(url, {"preview_builder": "1"})
        self.assertContains(preview, "Draft legal text")
        self.assertEqual(preview["X-Frame-Options"], "SAMEORIGIN")


    def test_text_only_and_empty_style_inputs_preserve_nested_styles_until_explicit_reset(self):
        heading = {
            "id": "heading", "type": "heading", "content": {"text": "Before"},
            "styles": {"color": "#fff", "font-size": "48px", "font-weight": "700"},
            "style_css": "color:#fff;font-size:48px;font-weight:700;padding-top:calc(1em + 2px);margin: 1em",
            "responsive": {"hidden_tablet": True},
        }
        self.home.published_structure = [{"id": "section", "type": "section", "children": [heading]}]
        self.home.save()
        url = reverse("management_page_blocks", args=[self.home.pk])

        def save(action, **fields):
            self.home.refresh_from_db()
            response = self.client.post(url, {
                "version": self.home.updated_at.isoformat(), "action": action, "block": "0.0", **fields,
            })
            self.assertEqual(response.status_code, 302)
            self.home.refresh_from_db()

        save("edit", **{"content-text": "Draft title", "style-color": ""})
        draft = self.home.draft_structure[0]["children"][0]
        self.assertEqual(draft, {**heading, "content": {"text": "Draft title"}})
        self.assertEqual(self.home.published_structure[0]["children"][0], heading)
        save("publish")
        self.assertEqual(self.home.published_structure[0]["children"][0], draft)
        save("save_block", **{"reset-color": "1", "style-font-weight": "600", "style-font-size": ""})
        public = self.home.published_structure[0]["children"][0]
        self.assertEqual(public["styles"]["font-size"], "48px")
        self.assertEqual(public["styles"]["font-weight"], "600")
        self.assertNotIn("color", public["styles"])
        self.assertIn("padding-top:calc(1em + 2px)", public["style_css"])
        self.assertIn("margin: 1em", public["style_css"])
