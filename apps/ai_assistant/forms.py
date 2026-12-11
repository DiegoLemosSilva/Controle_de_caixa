from datetime import date

from django import forms


class ProjectionForm(forms.Form):
    month = forms.DateField(
        label='Mês e ano',
        input_formats=['%Y-%m'],
        widget=forms.DateInput(attrs={'type': 'month', 'class': 'form-control'}, format='%Y-%m'),
    )

    def clean_month(self):
        value = self.cleaned_data['month']
        if not 1900 <= value.year <= 9998:
            raise forms.ValidationError('Informe um ano entre 1900 e 9998.')
        return date(value.year, value.month, 1)
