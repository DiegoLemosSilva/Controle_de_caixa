from django import forms
from django.utils import timezone

from .models import CardMachine, Revenue


class CardMachineForm(forms.ModelForm):
    class Meta:
        model = CardMachine
        fields = ['name', 'debit_rate', 'credit_rate', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'debit_rate': forms.NumberInput(
                attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100'}
            ),
            'credit_rate': forms.NumberInput(
                attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100'}
            ),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, business=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.business = business

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        queryset = CardMachine.objects.filter(business=self.business, name__iexact=name)
        if self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise forms.ValidationError('Já existe uma maquininha com este nome.')
        return name


class RevenueForm(forms.Form):
    """Lançamento de receita. A maquininha é validada pela empresa do usuário."""

    date = forms.DateField(
        label='Data',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        initial=timezone.localdate,
    )
    method = forms.ChoiceField(
        label='Forma de recebimento',
        choices=Revenue.METHOD_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    machine = forms.ModelChoiceField(
        label='Maquininha',
        queryset=CardMachine.objects.none(),
        required=False,
        empty_label='Selecione',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    gross_amount = forms.DecimalField(
        label='Valor bruto',
        max_digits=12,
        decimal_places=2,
        min_value=0.01,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )
    description = forms.CharField(
        label='Observação',
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['machine'].queryset = CardMachine.objects.filter(
            business=business, is_active=True
        )
