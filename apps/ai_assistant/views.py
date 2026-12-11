from decimal import Decimal

from django.utils import timezone
from django.views.generic import TemplateView

from apps.businesses.mixins import BusinessRequiredMixin

from .forms import ProjectionForm
from .projection import WEEKDAYS, build_projection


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
        projected = [day for day in days if day['samples']]
        revenue_total = sum((day['revenue'] for day in projected), Decimal('0.00'))
        expense_total = sum((day['expense'] for day in projected), Decimal('0.00'))
        context.update({
            'month': month,
            'days': days,
            'first_history_date': projection['first'],
            'projected_count': len(projected),
            'missing_count': len(days) - len(projected),
            'revenue_total': revenue_total,
            'expense_total': expense_total,
            'difference_total': revenue_total - expense_total,
        })
        return context
