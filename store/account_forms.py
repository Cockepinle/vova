from django import forms
from django.contrib.auth import get_user_model
from django.core.validators import RegexValidator
from django.db.models import Q


class RegistrationDetailsForm(forms.Form):
    name = forms.CharField(label="Имя и фамилия", required=False, max_length=301)
    email = forms.EmailField(label="Email", max_length=150)
    company = forms.CharField(label="Компания", required=False, max_length=180)
    phone = forms.CharField(
        label="Телефон", max_length=80, required=False,
        validators=[RegexValidator(r"^\+?[0-9() .-]+$", "Введите корректный номер телефона.")],
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if any(len(part) > 150 for part in name.split(" ", 1)):
            raise forms.ValidationError("Имя и фамилия должны содержать не более 150 символов каждое.")
        return name

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if self.user and email == self.user.email.lower():
            return self.user.email
        matches = get_user_model().objects.filter(Q(email__iexact=email) | Q(username__iexact=email))
        if self.user:
            matches = matches.exclude(pk=self.user.pk)
        if matches.exists():
            raise forms.ValidationError("Пользователь с таким email уже существует.")
        return email

    def clean_phone(self):
        phone = self.cleaned_data["phone"]
        if phone and not 7 <= sum(char.isdecimal() for char in phone) <= 15:
            raise forms.ValidationError("Введите телефон с 7–15 цифрами.")
        return phone

    def error_message(self):
        return " ".join(f"{self.fields[name].label}: {errors[0]}" for name, errors in self.errors.items())
