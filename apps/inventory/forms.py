from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from .models import Product
from .services import (
    VOLUME_UNIT_CHOICES,
    VOLUME_UNIT_L,
    VOLUME_UNIT_ML,
    get_or_create_pinga,
    to_liters,
)


class ProductForm(forms.ModelForm):
    """Produto da Pinga: nome, volume de 1 unidade (mL/L) e preço de venda."""

    volume_value = forms.DecimalField(
        label='Quanto tem 1 unidade vendida?', max_digits=12, decimal_places=3,
        min_value=Decimal('0.001'),
        widget=forms.NumberInput(attrs={
            'class': 'form-control', 'step': '0.001', 'min': '0.001', 'inputmode': 'decimal',
        }),
    )
    volume_unit = forms.ChoiceField(
        label='Medida', choices=VOLUME_UNIT_CHOICES, initial=VOLUME_UNIT_ML,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    field_order = ['name', 'volume_value', 'volume_unit', 'sale_price']

    class Meta:
        model = Product
        fields = ['name', 'sale_price']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
            'sale_price': forms.NumberInput(
                attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01', 'inputmode': 'decimal'}
            ),
        }

    def __init__(self, *args, business=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.business = business
        if self.instance.pk and self.instance.bulk_volume is not None and not self.is_bound:
            liters = self.instance.bulk_volume
            if liters < 1:
                self.initial['volume_value'] = (liters * 1000).normalize()
                self.initial['volume_unit'] = VOLUME_UNIT_ML
            else:
                self.initial['volume_value'] = liters.normalize()
                self.initial['volume_unit'] = VOLUME_UNIT_L

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        queryset = Product.objects.filter(business=self.business, name__iexact=name)
        if self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise forms.ValidationError('Já existe um produto com este nome.')
        return name

    def clean_sale_price(self):
        value = self.cleaned_data['sale_price']
        if value is None or value <= 0:
            raise forms.ValidationError('O preço de venda deve ser maior que zero.')
        return value

    def clean(self):
        cleaned = super().clean()
        value = cleaned.get('volume_value')
        unit = cleaned.get('volume_unit') or VOLUME_UNIT_ML
        if value is not None:
            try:
                self.instance.bulk_volume = to_liters(value, unit)
            except ValidationError as exc:
                self.add_error('volume_value', exc)
            else:
                # Necessário antes da validação do modelo (tanque e volume andam juntos).
                self.instance.bulk_stock = get_or_create_pinga(self.business)
        # Tudo é Pinga e vendido por unidade: definido no backend, nunca pelo navegador.
        self.instance.unit = Product.UNIT_UN
        return cleaned

    def save(self, commit=True):
        self.instance.unit = Product.UNIT_UN
        if commit:
            self.instance.bulk_stock = get_or_create_pinga(self.business)
            return super().save(commit=True)
        return super().save(commit=False)


class BulkMovementForm(forms.Form):
    """Entrada, perda ou ajuste do tanque, em litros."""

    KIND_CHOICES = [
        ('entry', 'Entrada (compra)'),
        ('loss', 'Perda'),
        ('adjustment', 'Ajuste (+ soma, − subtrai)'),
    ]

    kind = forms.ChoiceField(
        label='Tipo', choices=KIND_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    liters = forms.DecimalField(
        label='Litros', max_digits=12, decimal_places=3,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'}),
    )
    purchase_amount = forms.DecimalField(
        label='Valor da compra (R$) - só entrada', max_digits=12, decimal_places=2,
        required=False, min_value=Decimal('0'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
    )
    freight_amount = forms.DecimalField(
        label='Frete (R$) - só entrada', max_digits=12, decimal_places=2,
        required=False, min_value=Decimal('0'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
    )
    reason = forms.CharField(
        label='Motivo / observação', max_length=255, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('kind') != 'entry' and (
                cleaned.get('purchase_amount') is not None
                or cleaned.get('freight_amount') is not None):
            raise forms.ValidationError('Compra e frete só podem ser informados em entradas.')
        return cleaned


class BottleForm(forms.Form):
    product = forms.ModelChoiceField(
        label='Produto', queryset=Product.objects.none(), empty_label='Selecione o produto',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    units = forms.IntegerField(
        label='Quantidade de unidades', min_value=1,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '1'}),
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['product'].queryset = Product.objects.filter(
            business=business, is_active=True, bulk_stock__isnull=False,
        ).select_related('bulk_stock').order_by('name')
