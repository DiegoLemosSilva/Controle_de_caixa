(function () {
    'use strict';

    var root = document.querySelector('[data-pay]');
    if (!root) { return; }
    root.classList.add('is-enhanced');

    var ratesNode = document.getElementById('machines-rates');
    var rates = ratesNode ? JSON.parse(ratesNode.textContent || '{}') : {};
    var total = toCents(root.getAttribute('data-total'));
    var rows = Array.prototype.slice.call(root.querySelectorAll('[data-pay-row]'));
    var bar = root.querySelector('[data-pay-bar]');
    var paidEl = root.querySelector('[data-pay-paid]');
    var leftEl = root.querySelector('[data-pay-left]');
    var statusEl = root.querySelector('[data-pay-status]');
    var submits = Array.prototype.slice.call(root.querySelectorAll('[data-pay-submit]'));
    var addBtn = root.querySelector('[data-pay-add]');

    function toCents(value) {
        var n = parseFloat(String(value || '').replace(',', '.'));
        return isFinite(n) ? Math.round(n * 100) : 0;
    }

    function money(cents) {
        return 'R$ ' + (cents / 100).toLocaleString('pt-BR', {
            minimumFractionDigits: 2, maximumFractionDigits: 2
        });
    }

    function fromCents(cents) {
        return (cents / 100).toFixed(2);
    }

    function els(row) {
        return {
            method: row.querySelector('select[name$="-method"]'),
            machine: row.querySelector('select[name$="-machine"]'),
            amount: row.querySelector('input[name$="-amount"]'),
            machineWrap: row.querySelector('[data-pay-machine-wrap]'),
            preview: row.querySelector('[data-pay-preview]'),
            buttons: Array.prototype.slice.call(row.querySelectorAll('[data-method]')),
            fill: row.querySelector('[data-pay-fill]'),
            remove: row.querySelector('[data-pay-remove]')
        };
    }

    function isCard(method) {
        return method === 'debito' || method === 'credito';
    }

    function rowCents(row) {
        return toCents(els(row).amount.value);
    }

    function paidCents() {
        return rows.reduce(function (sum, row) {
            return row.hidden ? sum : sum + rowCents(row);
        }, 0);
    }

    function refreshRow(row) {
        var e = els(row);
        var method = e.method.value;
        e.buttons.forEach(function (btn) {
            var active = btn.getAttribute('data-method') === method;
            btn.classList.toggle('is-active', active);
            btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
        var card = isCard(method);
        if (e.machineWrap) { e.machineWrap.hidden = !card; }
        if (e.machine) {
            e.machine.required = card && rowCents(row) > 0;
            if (!card) {
                e.machine.value = '';
            } else if (!e.machine.value) {
                var options = Array.prototype.filter.call(e.machine.options, function (o) {
                    return o.value;
                });
                if (options.length === 1) { e.machine.value = options[0].value; }
            }
        }
        if (!e.preview) { return; }
        var cents = rowCents(row);
        if (cents <= 0) { e.preview.textContent = ''; return; }
        var rate = 0;
        if (card && e.machine && e.machine.value && rates[e.machine.value]) {
            rate = parseFloat(rates[e.machine.value][method]) || 0;
        }
        if (card && !e.machine.value) {
            e.preview.textContent = 'Escolha a maquininha do cartão.';
            return;
        }
        var fee = Math.round(cents * rate / 100);
        e.preview.textContent = rate
            ? 'Taxa ' + rate.toLocaleString('pt-BR') + '% (' + money(fee) + ') · líquido ' + money(cents - fee)
            : 'Sem taxa · líquido ' + money(cents);
    }

    function refresh() {
        rows.forEach(function (row) { if (!row.hidden) { refreshRow(row); } });
        var paid = paidCents();
        var left = total - paid;
        var pct = total > 0 ? Math.max(0, Math.min(100, Math.round(paid / total * 100))) : 0;
        if (paidEl) { paidEl.textContent = money(paid); }
        if (leftEl) { leftEl.textContent = money(Math.abs(left)); }
        if (bar) {
            bar.style.width = pct + '%';
            bar.classList.toggle('is-over', left < 0);
            bar.classList.toggle('is-done', left === 0 && paid > 0);
        }
        if (statusEl) {
            if (left === 0 && paid > 0) {
                statusEl.textContent = 'Pagamento completo';
                statusEl.setAttribute('data-state', 'done');
            } else if (left < 0) {
                statusEl.textContent = 'Passou ' + money(-left) + ' do total';
                statusEl.setAttribute('data-state', 'over');
            } else {
                statusEl.textContent = 'Falta ' + money(left);
                statusEl.setAttribute('data-state', 'pending');
            }
        }
        var ready = left === 0 && paid > 0 && total > 0;
        submits.forEach(function (btn) { btn.disabled = !ready; });
        var hiddenRow = rows.some(function (row) { return row.hidden; });
        if (addBtn) { addBtn.hidden = !hiddenRow || left <= 0; }
    }

    rows.forEach(function (row, index) {
        var e = els(row);
        var filled = e.amount.value !== '' || index === 0;
        row.hidden = !filled;

        e.buttons.forEach(function (btn) {
            btn.addEventListener('click', function () {
                e.method.value = btn.getAttribute('data-method');
                refresh();
            });
        });
        e.amount.addEventListener('input', refresh);
        e.amount.addEventListener('change', refresh);
        if (e.machine) { e.machine.addEventListener('change', refresh); }
        if (e.fill) {
            e.fill.addEventListener('click', function () {
                var others = paidCents() - rowCents(row);
                var value = Math.max(0, total - others);
                e.amount.value = value > 0 ? fromCents(value) : '';
                refresh();
                e.amount.focus();
            });
        }
        if (e.remove) {
            e.remove.addEventListener('click', function () {
                e.amount.value = '';
                if (index > 0) { row.hidden = true; }
                refresh();
            });
        }
    });

    if (addBtn) {
        addBtn.addEventListener('click', function () {
            var next = rows.filter(function (row) { return row.hidden; })[0];
            if (!next) { return; }
            next.hidden = false;
            var e = els(next);
            var left = total - paidCents();
            if (left > 0 && e.amount.value === '') { e.amount.value = fromCents(left); }
            refresh();
            e.amount.focus();
        });
    }

    // Primeira linha já sugere o total quando está vazia.
    var first = els(rows[0]);
    if (first.amount.value === '' && total > 0) { first.amount.value = fromCents(total); }

    refresh();
})();
