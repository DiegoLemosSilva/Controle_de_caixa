from datetime import date
from decimal import Decimal

from django.utils import timezone
from django.views.generic import TemplateView

from apps.businesses.mixins import BusinessRequiredMixin

from .forms import ProjectionForm
from .projection import WEEKDAYS, build_projection

ZERO = Decimal('0.00')


def _month_key(year, month):
    year, month = divmod(year * 12 + (month - 1), 12)
    return f'{year:04d}-{month + 1:02d}'


def _build_weeks(days):
    """Agrupa os dias em semanas (segunda a domingo) com subtotais."""
    weeks = []
    slots = [None] * days[0]['date'].weekday()
    for day in days:
        slots.append(day)
        if len(slots) == 7:
            weeks.append(slots)
            slots = []
    if slots:
        weeks.append(slots + [None] * (7 - len(slots)))

    result = []
    for slots in weeks:
        real = [d for d in slots if d is not None]
        estimated = [d for d in real if d['samples']]
        revenue = sum((d['revenue'] for d in estimated), ZERO)
        expense = sum((d['expense'] for d in estimated), ZERO)
        result.append({
            'slots': slots,
            'start': real[0]['date'],
            'end': real[-1]['date'],
            'revenue': revenue,
            'expense': expense,
            'difference': revenue - expense,
            'estimated_count': len(estimated),
            'day_count': len(real),
        })
    return result


class AnalysisListView(BusinessRequiredMixin, TemplateView):
    """Exibe a projeção mensal da empresa autenticada."""

    template_name = 'ai_assistant/analysis_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if 'month' in self.request.GET:
            form = ProjectionForm(self.request.GET)
        else:
            today = timezone.localdate()
            form = ProjectionForm({'month': today.strftime('%Y-%m')})
        context['form'] = form
        if not form.is_valid():
            return context

        month = form.cleaned_data['month']
        projection = build_projection(self.business, month.year, month.month)
        days = projection['days']
        for day in days:
            day['weekday'] = WEEKDAYS[day['date'].weekday()]
            day['difference'] = day['revenue'] - day['expense']
            if not day['samples']:
                day['confidence'] = 'none'
            elif len(day['samples']) < 3:
                day['confidence'] = 'limited'
            else:
                day['confidence'] = 'full'
            if not day['samples'] or day['difference'] == 0:
                day['tone'] = 'neutral'
            else:
                day['tone'] = 'positive' if day['difference'] > 0 else 'negative'
            day['is_weekend'] = day['date'].weekday() >= 5
        projected = [day for day in days if day['samples']]
        revenue_total = sum((day['revenue'] for day in projected), ZERO)
        expense_total = sum((day['expense'] for day in projected), ZERO)
        difference_total = revenue_total - expense_total
        today = timezone.localdate()
        context.update({
            'month': month,
            'days': days,
            'weeks': _build_weeks(days),
            'today': today,
            'first_history_date': projection['first'],
            'projected_count': len(projected),
            'missing_count': len(days) - len(projected),
            'confidence_percent': int(len(projected) * 100 / len(days)),
            'revenue_total': revenue_total,
            'expense_total': expense_total,
            'difference_total': difference_total,
            'difference_tone': (
                'neutral' if difference_total == 0
                else 'positive' if difference_total > 0 else 'negative'
            ),
            'previous_month_key': _month_key(month.year, month.month - 1),
            'next_month_key': _month_key(month.year, month.month + 1),
        })
        return context
