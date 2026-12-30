(function () {
    'use strict';

    var form = document.querySelector('[data-bottle-form]');
    if (!form) {
        return;
    }

    var unitsInput = form.querySelector('input[name="units"]');
    var preview = form.querySelector('[data-preview]');
    var submit = form.querySelector('[data-submit]');
    var outNeed = form.querySelector('[data-out="need"]');
    var outAfter = form.querySelector('[data-out="after"]');
    var outStock = form.querySelector('[data-out="stock"]');
    var outStatus = form.querySelector('[data-out="status"]');

    var fmt = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 3 });

    // Litros -> mililitros inteiros, evitando erros de ponto flutuante.
    function toMl(value) {
        return Math.round(parseFloat(value) * 1000);
    }

    function selectedProduct() {
        return form.querySelector('input[name="product"]:checked');
    }

    function readUnits() {
        var n = parseInt(unitsInput.value, 10);
        return isNaN(n) || n < 1 ? 0 : n;
    }

    function setState(state) {
        preview.classList.remove('bk-preview--ok', 'bk-preview--bad');
        if (state) {
            preview.classList.add('bk-preview--' + state);
        }
    }

    function reset(message) {
        outNeed.textContent = '—';
        outAfter.textContent = '—';
        outStock.textContent = '—';
        outStatus.textContent = message;
        setState(null);
        submit.disabled = false;
    }

    function update() {
        var product = selectedProduct();
        var units = readUnits();

        if (!product || units < 1) {
            reset(!product ? 'Escolha o produto e a quantidade.' : 'Informe a quantidade de garrafas.');
            return;
        }

        var volumeMl = toMl(product.getAttribute('data-volume'));
        var tankMl = toMl(product.getAttribute('data-tank'));
        var stock = parseFloat(product.getAttribute('data-stock'));
        var needMl = volumeMl * units;
        var afterMl = tankMl - needMl;

        outNeed.textContent = fmt.format(needMl / 1000) + ' L';
        outAfter.textContent = fmt.format(afterMl / 1000) + ' L';
        outStock.textContent = fmt.format(stock + units) + ' un';

        if (afterMl < 0) {
            outStatus.textContent = 'Faltam ' + fmt.format(-afterMl / 1000) + ' L no tanque.';
            setState('bad');
            submit.disabled = true;
        } else {
            outStatus.textContent = 'Há líquido suficiente no tanque.';
            setState('ok');
            submit.disabled = false;
        }
    }

    function changeUnits(delta) {
        var next = Math.max(1, readUnits() + delta);
        unitsInput.value = next;
        update();
    }

    form.querySelectorAll('[data-step]').forEach(function (button) {
        button.addEventListener('click', function () {
            changeUnits(parseInt(button.getAttribute('data-step'), 10));
        });
    });

    form.querySelectorAll('[data-set]').forEach(function (button) {
        button.addEventListener('click', function () {
            unitsInput.value = button.getAttribute('data-set');
            update();
        });
    });

    form.querySelectorAll('input[name="product"]').forEach(function (radio) {
        radio.addEventListener('change', update);
    });
    unitsInput.addEventListener('input', update);

    update();
}());
