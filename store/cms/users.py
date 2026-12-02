from django import forms
from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from ..access import SECTION_LABELS, SECTION_PERMISSIONS, has_section_access
from .common import log_change, management_required


User = get_user_model()
PERMISSION_LABELS = {
    SECTION_PERMISSIONS[section]: label for section, label in SECTION_LABELS.items()
}
PERMISSION_LABELS[SECTION_PERMISSIONS["legal"]] = "Юридические документы (требуется доступ к страницам)"


def assignable_permissions(actor):
    allowed = set(PERMISSION_LABELS)
    if not actor.is_superuser:
        allowed &= actor.get_all_permissions()
        allowed.discard(SECTION_PERMISSIONS["users"])
    return allowed


def can_edit_user(actor, account):
    if actor.pk == account.pk or account.is_superuser:
        return False
    if actor.is_superuser:
        return True
    allowed = assignable_permissions(actor)
    account_permissions = account.user_permissions.select_related("content_type")
    group_permissions = Permission.objects.filter(group__user=account).select_related("content_type")
    return all(
        f"{permission.content_type.app_label}.{permission.codename}" in allowed
        for permission in [*account_permissions, *group_permissions]
    )


class StaffAccountForm(forms.ModelForm):
    password1 = forms.CharField(label="Новый пароль", strip=False, required=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Подтверждение пароля", strip=False, required=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    sections = forms.MultipleChoiceField(label="Доступ к разделам", required=False,
                                         widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email", "is_active")

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.allowed_permissions = assignable_permissions(actor)
        inherited = {
            f"{app}.{code}" for app, code in Permission.objects.filter(group__user=self.instance)
            .values_list("content_type__app_label", "codename")
        } if self.instance.pk else set()
        self.inherited_sections = [label for key, label in PERMISSION_LABELS.items() if key in inherited]
        self.fields["sections"].choices = [
            (key, label) for key, label in PERMISSION_LABELS.items() if key in self.allowed_permissions
        ]
        if self.instance.pk:
            self.initial["sections"] = [
                f"{app}.{code}" for app, code in self.instance.user_permissions
                .values_list("content_type__app_label", "codename")
            ]
            self.fields["password1"].help_text = "Оставьте оба поля пустыми, чтобы сохранить текущий пароль."
        else:
            self.fields["password1"].required = True
            self.fields["password2"].required = True

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("password1", "") != cleaned.get("password2", ""):
            self.add_error("password2", "Пароли не совпадают.")
        return cleaned

    def _post_clean(self):
        super()._post_clean()
        if password := self.cleaned_data.get("password1"):
            try:
                password_validation.validate_password(password, self.instance)
            except ValidationError as error:
                self.add_error("password1", error)

    def save(self):
        account = super().save(commit=False)
        account.is_staff = True
        if password := self.cleaned_data.get("password1"):
            account.set_password(password)
        account.save()
        managed = Permission.objects.filter(
            content_type__app_label="store",
            codename__in=[key.split(".")[1] for key in self.allowed_permissions],
        )
        selected = [key.split(".")[1] for key in self.cleaned_data["sections"]]
        account.user_permissions.remove(*managed.exclude(codename__in=selected))
        account.user_permissions.add(*managed.filter(codename__in=selected))
        return account


@management_required
@require_GET
@never_cache
def staff_list(request):
    page = Paginator(User.objects.filter(is_staff=True).order_by("username"), 25).get_page(request.GET.get("page"))
    return render(request, "store/management/staff_list.html", {
        "section": "users", "page": page,
        "rows": [(account, can_edit_user(request.user, account)) for account in page],
    })


@management_required
@require_http_methods(["GET", "POST"])
@never_cache
def staff_form(request, user_id=None):
    with transaction.atomic():
        accounts = User.objects.filter(is_staff=True)
        actor = request.user
        account = None
        if request.method == "POST":
            locked = {
                user.pk: user for user in accounts.select_for_update()
                .filter(pk__in=[actor.pk, user_id]).order_by("pk")
            }
            actor = locked.get(actor.pk)
            if actor is None or not has_section_access(actor, "users"):
                raise PermissionDenied
            if user_id is not None:
                account = locked.get(user_id)
                if account is None:
                    raise Http404
        elif user_id is not None:
            account = get_object_or_404(accounts, pk=user_id)
        if account and not can_edit_user(actor, account):
            raise PermissionDenied
        form = StaffAccountForm(
            request.POST if request.method == "POST" else None,
            actor=actor, instance=account,
        )
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
                    saved = form.save()
                    log_change(request, saved, CHANGE if account else ADDITION, "Учётная запись сотрудника сохранена через CMS")
            except IntegrityError:
                form.add_error("username", "Не удалось сохранить учётную запись. Проверьте уникальность логина.")
            else:
                messages.success(request, "Учётная запись сотрудника сохранена.")
                return redirect("management_users")
    return render(request, "store/management/staff_form.html", {
        "section": "users", "form": form, "account": account,
    })
