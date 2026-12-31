from django import forms


class CardForm(forms.Form):
    name = forms.CharField(
        label='Nome do cartão', max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex.: Nubank'}),
    )
    due_day = forms.IntegerField(
        label='Dia do vencimento', min_value=1, max_value=31,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'max': '31'}),
    )


class PurchaseForm(forms.Form):
    date = forms.DateField(
        label='Data da compra',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}, format='%Y-%m-%d'),
    )
    description = forms.CharField(
        label='Descrição', max_length=255,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    amount = forms.DecimalField(
        label='Valor', max_digits=12, decimal_places=2, min_value=0.01,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
    )
