"""Exclusão definitiva de contas a pagar (pagas ou não)."""
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Payable, PayableSeries, SuppressedOccurrence


@transaction.atomic
def delete_payable(business, payable_id, user, scope):
    """Exclui uma conta ou a série desde o início do seu mês."""
    if scope not in ('single', 'series'):
        raise ValidationError('Escolha uma opção válida de exclusão.')

    original = Payable.objects.filter(pk=payable_id, business=business).values('series_id').first()
    if original is None:
        raise ValidationError('Conta não encontrada.')
    series = None
    if original['series_id']:
        series = PayableSeries.objects.select_for_update().get(
            pk=original['series_id'], business=business
        )
    payable = Payable.objects.select_for_update().get(pk=payable_id, business=business)
    if payable.series_id != original['series_id']:
        raise ValidationError('A conta foi alterada. Tente novamente.')
    if hasattr(payable, 'card_invoice'):
        raise ValidationError(
            'Esta conta é a fatura de um cartão e não pode ser excluída. '
            'Remova as compras em Cartões.'
        )

    if scope == 'series':
        if series is None:
            raise ValidationError('Esta conta não pertence a uma série.')
        cutoff = payable.due_date.replace(day=1)
        occurrences = list(
            series.payables.select_for_update().filter(business=business).order_by('pk')
        )
        if (series.kind in (PayableSeries.KIND_FIXED, PayableSeries.KIND_WEEKLY)
                and any(item.scheduled_date is None and item.detached_from_series
                        for item in occurrences)):
            raise ValidationError(
                'Há ocorrências antigas editadas sem data original. '
                'Não é possível determinar com segurança o limite da série.'
            )
        if any(item.scheduled_date is not None
               and (item.scheduled_date < cutoff) != (item.due_date < cutoff)
               for item in occurrences):
            raise ValidationError(
                'Há ocorrências movidas entre meses que cruzam o limite escolhido. '
                'Ajuste as datas antes de excluir a série.'
            )
        affected = [item for item in occurrences if item.due_date >= cutoff]
    else:
        affected = [payable]
        cutoff = None

    if series and series.kind in (PayableSeries.KIND_FIXED, PayableSeries.KIND_WEEKLY):
        if any(item.scheduled_date is None and item.detached_from_series for item in affected):
            raise ValidationError('Não é possível identificar a data original de uma ocorrência editada antiga.')

    if series and scope == 'single':
        scheduled = payable.scheduled_date or payable.due_date
        SuppressedOccurrence.objects.get_or_create(
            series=series, scheduled_date=scheduled, defaults={'deleted_by': user}
        )
    elif series and scope == 'series':
        if series.generation_end is None or cutoff < series.generation_end:
            series.generation_end = cutoff
            series.save(update_fields=['generation_end', 'updated_at'])

    ids = [item.pk for item in affected]
    Payable.objects.filter(pk__in=ids, business=business).delete()
    return len(ids)
