(function () {
    'use strict';

    var form = document.getElementById('revenue-form');
    if (!form) {
        return;
    }

    var ratesElement = document.getElementById('machines-rates');
    var rates = ratesElement ? JSON.parse(ratesElement.textContent) : {};
    var method = form.querySelector('[name="method"]');
    var machine = form.querySelector('[name="machine"]');
    var gross = form.querySelector('[name="gross_amount"]');
    var machineGroup = document.getElementById('machine-group');
    var preview = document.getElementById('revenue-preview');
    var isCard = function () {
        return method.value === 'debito' || method.value === 'credito';
    };

    function formatMoney(value) {
        return value.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
    }

    function update() {
        var card = isCard();
        machineGroup.hidden = !card;
        machine.required = card;
        if (!card) {
            machine.value = '';
        }

        var amount = parseFloat(gross.value);
        if (!amount || amount <= 0) {
            preview.textContent = '';
            return;
        }

        var rate = 0;
        if (card && machine.value && rates[machine.value]) {
            rate = parseFloat(rates[machine.value][method.value]) || 0;
        }
        var fee = Math.round(amount * rate) / 100;
        var net = Math.round((amount - fee) * 100) / 100;
        preview.textContent = 'Bruto ' + formatMoney(amount) + ' · Taxa ' + formatMoney(fee) +
            (card ? ' (' + rate.toLocaleString('pt-BR') + '%)' : '') +
            ' · Líquido ' + formatMoney(net);
    }

    [method, machine, gross].forEach(function (field) {
        field.addEventListener('input', update);
        field.addEventListener('change', update);
    });
    update();

    document.querySelectorAll('.js-confirm-cancel').forEach(function (cancelForm) {
        cancelForm.addEventListener('submit', function (event) {
            if (!window.confirm('Cancelar esta receita? O histórico será preservado.')) {
                event.preventDefault();
            }
        });
    });

    document.querySelectorAll('.js-confirm-delete').forEach(function (deleteForm) {
        deleteForm.addEventListener('submit', function (event) {
            if (!window.confirm('Excluir definitivamente esta receita cancelada? Esta ação não pode ser desfeita.')) {
                event.preventDefault();
            }
        });
    });
})();
