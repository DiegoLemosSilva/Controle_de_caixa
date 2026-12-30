import calendar
from datetime import date

from django import forms

MAX_PERIOD_DAYS = 3660


class PeriodForm(forms.Form):
    start = forms.DateField(
        label='De',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}, format='%Y-%m-%d'),
    )
    end = forms.DateField(
        label='Até',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}, format='%Y-%m-%d'),
    )

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start'), cleaned.get('end')
        if start and end:
            if end < start:
                raise forms.ValidationError('A data final deve ser igual ou posterior à inicial.')
            if (end - start).days > MAX_PERIOD_DAYS:
                raise forms.ValidationError('Escolha um período de no máximo 10 anos.')
            if start.year < 1900 or end.year > 9998:
                raise forms.ValidationError('Informe datas entre 1900 e 9998.')
        return cleaned


def month_bounds(year, month):
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
