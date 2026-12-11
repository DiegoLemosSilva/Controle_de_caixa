"""
Regras de negócio para contas a pagar.

Uma conta tem apenas duas situações práticas: paga ou não paga (não há
pagamento parcial nem registro separado de pagamento). Os gastos
realizados do sistema (Planejamento, Projeção e indicadores) somam o
valor das contas com situação "Paga", pela data prevista (vencimento).
"""

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Payable


def mark_payable_as_paid(payable, user=None):
    """Marca a conta como paga."""
    with transaction.atomic():
        payable = Payable.objects.select_for_update().get(pk=payable.pk)
        if payable.status == Payable.STATUS_CANCELLED:
            raise ValidationError('Não é possível pagar uma conta cancelada.')
        if payable.status == Payable.STATUS_PAID:
            raise ValidationError('Esta conta já está paga.')
        payable.status = Payable.STATUS_PAID
        payable.save(update_fields=['status', 'updated_at'])
        return payable


def reopen_payable(payable):
    """Volta a conta paga para "não paga" (pendente)."""
    with transaction.atomic():
        payable = Payable.objects.select_for_update().get(pk=payable.pk)
        if payable.status == Payable.STATUS_CANCELLED:
            raise ValidationError('Não é possível reabrir uma conta cancelada.')
        payable.status = Payable.STATUS_PENDING
        payable.save(update_fields=['status', 'updated_at'])
        return payable
