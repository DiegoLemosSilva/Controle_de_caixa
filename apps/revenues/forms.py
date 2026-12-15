from django import forms
from django.utils import timezone

from apps.payables.models import WEEKDAY_CHOICES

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


class ScheduledReceiveForm(RevenueForm):
    """Confirmação de recebimento: o usuário escolhe a forma, a data e a maquininha."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        del self.fields['description']
        self.fields['date'].label = 'Data do recebimento'
        self.fields['gross_amount'].label = 'Valor recebido (bruto)'


class ScheduledRevenueCreateForm(forms.Form):
    """
    Cadastro de receita a receber: avulsa ("Única") ou recorrente (Fixa mensal,
    Semanal ou Parcelada). Nada disso entra nos totais até o recebimento.
    """

    MODE_SINGLE = 'single'
    MODE_FIXED = 'fixed'
    MODE_WEEKLY = 'weekly'
    MODE_INSTALLMENT = 'installment'
    MODE_CHOICES = [
        (MODE_SINGLE, 'Única'),
        (MODE_FIXED, 'Fixa mensal'),
        (MODE_WEEKLY, 'Semanal'),
        (MODE_INSTALLMENT, 'Parcelada'),
    ]

    mode = forms.ChoiceField(
        choices=MODE_CHOICES, initial=MODE_SINGLE, widget=forms.HiddenInput()
    )
    description = forms.CharField(
        max_length=255, widget=forms.TextInput(attrs={'class': 'form-control'})
    )
    amount = forms.DecimalField(
        max_digits=12, decimal_places=2, min_value=0.01,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )
    due_date = forms.DateField(
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'})
    )
    day_of_month = forms.IntegerField(
        required=False, min_value=1, max_value=31,
        widget=forms.NumberInput(attrs={'class': 'form-control'}),
    )
    weekday = forms.ChoiceField(
        choices=WEEKDAY_CHOICES, required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    total_installments = forms.IntegerField(
        required=False, min_value=2, max_value=120,
        widget=forms.NumberInput(attrs={'class': 'form-control'}),
    )

    def clean(self):
        cleaned = super().clean()
        mode = cleaned.get('mode')
        if mode == self.MODE_FIXED and not cleaned.get('day_of_month'):
            self.add_error('day_of_month', 'Informe o dia do mês para uma receita fixa.')
        if mode == self.MODE_WEEKLY and cleaned.get('weekday') in (None, ''):
            self.add_error('weekday', 'Informe o dia da semana para uma receita semanal.')
        if mode == self.MODE_INSTALLMENT and not cleaned.get('total_installments'):
            self.add_error('total_installments', 'Informe o número de parcelas.')
        return cleaned


class ScheduledRevenueUpdateForm(forms.Form):
    """Edição de uma receita prevista ainda pendente."""

    description = forms.CharField(
        max_length=255, widget=forms.TextInput(attrs={'class': 'form-control'})
    )
    amount = forms.DecimalField(
        label='Valor', max_digits=12, decimal_places=2, min_value=0.01,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )
    due_date = forms.DateField(
        widget=forms.DateInput(
            attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'
        )
    )


class RevenueSeriesUpdateForm(forms.Form):
    """Edição em massa de uma série fixa/semanal (apenas previsões futuras pendentes)."""

    description = forms.CharField(
        max_length=255, widget=forms.TextInput(attrs={'class': 'form-control'})
    )
    amount = forms.DecimalField(
        max_digits=12, decimal_places=2, min_value=0.01,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )
