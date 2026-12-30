from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.core.constants import PAYMENT_METHOD_CHOICES
from apps.customers.models import Customer


class ReceivablePaymentForm(forms.Form):
    """
    Recebimento de fiado: valor, forma de pagamento e data. A distribuição
    entre as dívidas em aberto do cliente é feita pelo sistema (FIFO).
    """

    paid_at = forms.DateField(
        label='Data do recebimento',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        initial=timezone.localdate,
    )
    amount = forms.DecimalField(
        label='Valor',
        max_digits=12, decimal_places=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
    )
    method = forms.ChoiceField(
        label='Forma de pagamento',
        choices=PAYMENT_METHOD_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )


class ReceivableCreateForm(forms.Form):
    """Lançamento direto de fiado: data, valor e descrição."""

    date = forms.DateField(
        label='Data do fiado',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        initial=timezone.localdate,
    )
    amount = forms.DecimalField(
        label='Valor',
        max_digits=12, decimal_places=2, min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )
    description = forms.CharField(
        label='Descrição',
        max_length=255, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex.: compras do dia 10'}),
    )


class ReceivableQuickForm(ReceivableCreateForm):
    """Lançamento rápido de fiado: escolhe o cliente (ativo, da própria empresa)."""

    field_order = ['customer', 'date', 'amount', 'description']

    customer = forms.ModelChoiceField(
        label='Cliente',
        queryset=Customer.objects.none(),
        empty_label='Selecione o cliente',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['customer'].queryset = Customer.objects.filter(
            business=business, is_active=True
        ).order_by('name')
