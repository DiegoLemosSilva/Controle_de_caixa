(function () {
    'use strict';

    /* =====================================================
       Utilitários
       ===================================================== */
    function qs(sel, ctx) { return (ctx || document).querySelector(sel); }
    function qsa(sel, ctx) { return Array.from((ctx || document).querySelectorAll(sel)); }

    var ratesElement = qs('#machines-rates');
    var rates = ratesElement ? JSON.parse(ratesElement.textContent) : {};

    /* =====================================================
       Botões segmentados — Situação (Recebida / A receber)
       ===================================================== */
    var stateSelect = qs('[name="receipt_state"]');
    if (stateSelect) {
        qsa('[data-state]').forEach(function (btn) {
            btn.addEventListener('click', function () {
                qsa('[data-state]').forEach(function (b) { b.classList.remove('rv-method-btn--active'); });
                btn.classList.add('rv-method-btn--active');
                stateSelect.value = btn.dataset.state;
                stateSelect.dispatchEvent(new Event('change'));
                updateRepeatVisibility();
            });
        });
        // Restaura estado após repost com erros
        var currentState = stateSelect.value || 'received';
        qsa('[data-state]').forEach(function (btn) {
            btn.classList.toggle('rv-method-btn--active', btn.dataset.state === currentState);
        });
    }

    /* =====================================================
       Botões segmentados — Forma de recebimento
       ===================================================== */
    var methodSelect = qs('[name="method"]');
    var machineGroup = qs('#machine-group');
    if (methodSelect) {
        qsa('[data-method]').forEach(function (btn) {
            btn.addEventListener('click', function () {
                qsa('[data-method]').forEach(function (b) { b.classList.remove('rv-method-btn--active'); });
                btn.classList.add('rv-method-btn--active');
                methodSelect.value = btn.dataset.method;
                methodSelect.dispatchEvent(new Event('change'));
                updateMachineVisibility();
                updatePreview();
            });
        });
        // Restaura estado após repost com erros
        var currentMethod = methodSelect.value || 'dinheiro';
        qsa('[data-method]').forEach(function (btn) {
            btn.classList.toggle('rv-method-btn--active', btn.dataset.method === currentMethod);
        });
    }

    function isCard() {
        return methodSelect && (methodSelect.value === 'debito' || methodSelect.value === 'credito');
    }

    function updateMachineVisibility() {
        if (!machineGroup) { return; }
        machineGroup.hidden = !isCard();
        var machine = qs('[name="machine"]');
        if (machine) {
            machine.required = isCard();
            if (!isCard()) { machine.value = ''; }
        }
    }

    /* =====================================================
       Prévia ao vivo (bruto → taxa → líquido)
       ===================================================== */
    var grossInput = qs('[name="gross_amount"]');
    var previewEl  = qs('#revenue-preview');

    function formatMoney(v) {
        return v.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
    }

    function updatePreview() {
        if (!previewEl) { return; }
        var amount = parseFloat(grossInput ? grossInput.value : '');
        if (!amount || amount <= 0) { previewEl.textContent = ''; return; }
        var rate = 0;
        if (isCard()) {
            var machine = qs('[name="machine"]');
            if (machine && machine.value && rates[machine.value]) {
                rate = parseFloat(rates[machine.value][methodSelect.value]) || 0;
            }
        }
        var fee = Math.round(amount * rate) / 100;
        var net = Math.round((amount - fee) * 100) / 100;
        previewEl.textContent = 'Líquido ' + formatMoney(net) +
            (rate ? ' (taxa ' + rate.toLocaleString('pt-BR') + '%, R$ ' + fee.toFixed(2).replace('.', ',') + ')' : '');
    }

    if (grossInput) {
        grossInput.addEventListener('input', updatePreview);
        grossInput.addEventListener('change', updatePreview);
    }
    if (methodSelect) {
        methodSelect.addEventListener('change', updatePreview);
    }
    var machineSelect = qs('[name="machine"]');
    if (machineSelect) {
        machineSelect.addEventListener('change', updatePreview);
    }

    /* =====================================================
       Visibilidade repetição / parcelas
       ===================================================== */
    var repeatSelect     = qs('[name="repeat"]');
    var receiptState     = stateSelect;
    var repeatGroup      = qs('#repeat-group');
    var repeatHelp       = qs('#repeat-help');
    var installmentsGrp  = qs('#installments-group');
    var installmentsInp  = qs('[name="installments"]');

    function updateRepeatVisibility() {
        if (!repeatGroup || !repeatHelp) { return; }
        var pending = receiptState && receiptState.value === 'pending';
        repeatGroup.hidden   = !pending;
        repeatHelp.hidden    = !pending;
        if (repeatSelect) { repeatSelect.disabled = !pending; }
        if (!installmentsGrp || !installmentsInp) { return; }
        var parcelada = pending && repeatSelect && repeatSelect.value === 'installment';
        installmentsGrp.hidden  = !parcelada;
        installmentsInp.disabled = !parcelada;
        installmentsInp.required = parcelada;
    }

    if (repeatSelect) {
        repeatSelect.addEventListener('change', updateRepeatVisibility);
    }
    if (receiptState) {
        receiptState.addEventListener('change', updateRepeatVisibility);
    }

    /* =====================================================
       Inicialização
       ===================================================== */
    updateMachineVisibility();
    updateRepeatVisibility();
    updatePreview();

    /* =====================================================
       Chips de filtro por situação
       ===================================================== */
    qsa('.rv-filter-chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
            qsa('.rv-filter-chip').forEach(function (c) { c.classList.remove('rv-filter-chip--active'); });
            chip.classList.add('rv-filter-chip--active');
            var filter = chip.dataset.filter;
            qsa('[data-status]').forEach(function (entry) {
                if (filter === 'all') {
                    entry.hidden = false;
                } else {
                    entry.hidden = entry.dataset.status !== filter;
                }
            });
            /* Oculta cabeçalho do dia se não houver entradas visíveis */
            qsa('[data-day-group]').forEach(function (group) {
                var visible = group.querySelectorAll('[data-status]:not([hidden])').length;
                group.hidden = visible === 0;
            });
        });
    });

    /* =====================================================
       Confirmações de ações destrutivas
       ===================================================== */
    document.addEventListener('submit', function (event) {
        var form = event.target;
        var msg = null;
        if (form.classList.contains('js-confirm-cancel')) {
            msg = 'Cancelar esta receita? O histórico será preservado.';
        } else if (form.classList.contains('js-confirm-delete')) {
            msg = 'Excluir este lançamento? Ele deixará de contar nos totais. O histórico de auditoria será preservado.';
        } else if (form.classList.contains('js-confirm-undo')) {
            msg = 'Desfazer o recebimento? A receita será cancelada e a previsão voltará a ficar pendente.';
        } else if (form.classList.contains('js-confirm-series')) {
            msg = 'Cancelar esta recorrência a partir do mês aberto? Os meses anteriores e os lançamentos já recebidos serão mantidos.';
        } else if (form.classList.contains('js-confirm-series-delete')) {
            msg = 'Excluir esta recorrência e os lançamentos cancelados dela? Lançamentos recebidos e pendentes serão mantidos.';
        }
        if (msg && !window.confirm(msg)) {
            event.preventDefault();
        }
    });

})();
