(function () {
    'use strict';

    document.querySelectorAll('[data-width]').forEach(function (el) {
        var value = parseFloat(el.getAttribute('data-width'));
        if (!isNaN(value)) {
            el.style.width = Math.max(0, Math.min(100, value)) + '%';
        }
    });

    var form = document.querySelector('[data-bulk-form]');
    if (!form) {
        return;
    }

    var radios = form.querySelectorAll('input[name="kind"]');
    var entryOnly = form.querySelectorAll('[data-entry-only]');
    var hint = form.querySelector('[data-liters-hint]');
    var reasonOpt = form.querySelector('[data-reason-opt]');
    var litersInput = form.querySelector('input[name="liters"]');

    var HINTS = {
        entry: 'Litros que entram no tanque.',
        loss: 'Litros perdidos; saem do tanque.',
        adjustment: 'Use sinal negativo para subtrair.'
    };

    function currentKind() {
        var checked = form.querySelector('input[name="kind"]:checked');
        return checked ? checked.value : 'entry';
    }

    function update() {
        var kind = currentKind();
        var isEntry = kind === 'entry';

        entryOnly.forEach(function (container) {
            container.hidden = !isEntry;
            container.querySelectorAll('input').forEach(function (input) {
                input.disabled = !isEntry;
            });
        });

        if (hint) {
            hint.textContent = HINTS[kind] || HINTS.entry;
        }
        if (reasonOpt) {
            reasonOpt.textContent = kind === 'adjustment' ? 'obrigatório' : 'opcional';
        }
        if (litersInput) {
            litersInput.min = kind === 'adjustment' ? '' : '0.001';
        }
    }

    radios.forEach(function (radio) {
        radio.addEventListener('change', update);
    });
    update();
}());
