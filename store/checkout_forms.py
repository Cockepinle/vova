from django import forms
from django.core.validators import RegexValidator

from .models import Order


class InvoiceDetailsForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ("company", "company_inn", "company_kpp")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        company = self.fields["company"]
        company.required = True
        company.error_messages["required"] = "Укажите наименование организации для счёта."
        inn = self.fields["company_inn"]
        inn.required = True
        inn.error_messages["required"] = "Укажите ИНН организации для счёта."
        inn.validators.append(RegexValidator(r"^(?:[0-9]{10}|[0-9]{12})$", "Введите ИНН из 10 или 12 цифр."))
