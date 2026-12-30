from datetime import date

from django.utils import timezone
from django.views.generic import TemplateView

from apps.businesses.mixins import BusinessRequiredMixin

from .forms import PeriodForm, month_bounds
from .report import build_report


class ReportView(BusinessRequiredMixin, TemplateView):
    """Relatório financeiro e operacional do período. Somente o dono."""

    template_name = 'reports/report.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        if 'start' in self.request.GET or 'end' in self.request.GET:
            form = PeriodForm(self.request.GET)
        else:
            first, last = month_bounds(today.year, today.month)
            form = PeriodForm({'start': first.isoformat(), 'end': last.isoformat()})
        context['form'] = form
        context['today'] = today
        context['year_start'] = date(today.year, 1, 1)
        context['month_start'], context['month_end'] = month_bounds(today.year, today.month)
        if form.is_valid():
            context['report'] = build_report(
                self.business, form.cleaned_data['start'], form.cleaned_data['end']
            )
        return context
