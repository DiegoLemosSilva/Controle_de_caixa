from decimal import Decimal

from django import forms

from apps.customers.models import Customer
from apps.inventory.models import Product
from apps.inventory.services import stock_balances
from apps.revenues.models import CardMachine, Revenue

PAYMENT_ROWS = 4


class TabOpenForm(forms.Form):
    """Abertura de comanda: o cliente é digitado/pesquisado pelo nome."""

    customer = forms.CharField(
        label='Cliente', max_length=150,
        error_messages={'required': 'Informe o nome de um cliente cadastrado.'},
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'list': 'tab-customers', 'autocomplete': 'off',
            'placeholder': 'Digite para pesquisar o cliente', 'autofocus': True,
        }),
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.customers = Customer.objects.filter(
            business=business, is_active=True
        ).order_by('name')

    def clean_customer(self):
        name = ' '.join(self.cleaned_data['customer'].split())
        matches = list(self.customers.filter(name__iexact=name)[:2])
        if not matches:
            raise forms.ValidationError(
                'Cliente não encontrado. Escolha um cliente cadastrado na lista.'
            )
        if len(matches) > 1:
            raise forms.ValidationError(
                'Há mais de um cliente com esse nome. Diferencie os cadastros.'
            )
        return matches[0]


class StockSelect(forms.Select):
    """Select que desativa os produtos sem estoque."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.disabled_values = frozenset()

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(
            name, value, label, selected, index, subindex=subindex, attrs=attrs,
        )
        if str(getattr(value, 'value', value)) in self.disabled_values:
            option['attrs']['disabled'] = True
        return option


class TabItemForm(forms.Form):
    product = forms.ModelChoiceField(
        label='Produto', queryset=Product.objects.none(), empty_label='Selecione o produto',
        widget=StockSelect(attrs={'class': 'form-select'}),
    )
    quantity = forms.DecimalField(
        label='Quantidade', max_digits=12, decimal_places=3, min_value=Decimal('0.001'),
        initial=1,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0.001'}),
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        products = Product.objects.filter(business=business, is_active=True).order_by('name')
        self.fields['product'].queryset = products
        balances = stock_balances(business)

        def label(product):
            stock = balances.get(product.pk, Decimal('0'))
            if stock <= 0:
                return f'{product.name} (sem estoque)'
            return f'{product.name} ({stock.normalize():f} em estoque)'

        self.fields['product'].label_from_instance = label
        self.fields['product'].widget.disabled_values = frozenset(
            str(pk) for pk in products.values_list('pk', flat=True)
            if balances.get(pk, Decimal('0')) <= 0
        )


class TabPaymentRowForm(forms.Form):
    """Uma linha de pagamento. Linhas sem valor são ignoradas."""

    method = forms.ChoiceField(
        label='Forma de pagamento', choices=Revenue.METHOD_CHOICES, required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    machine = forms.ModelChoiceField(
        label='Maquininha', queryset=CardMachine.objects.none(), required=False,
        empty_label='Sem maquininha', widget=forms.Select(attrs={'class': 'form-select'}),
    )
    amount = forms.DecimalField(
        label='Valor', max_digits=12, decimal_places=2, required=False,
        min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['machine'].queryset = CardMachine.objects.filter(
            business=business, is_active=True
        )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('amount') and not cleaned.get('method'):
            self.add_error('method', 'Informe a forma de pagamento.')
        return cleaned

    def is_filled(self):
        return bool(self.cleaned_data.get('amount'))
