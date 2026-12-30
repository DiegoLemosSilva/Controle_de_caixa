(function () {
    'use strict';

    document.querySelectorAll('[data-width]').forEach(function (el) {
        var value = parseFloat(el.getAttribute('data-width'));
        if (!isNaN(value)) {
            el.style.width = Math.max(0, Math.min(100, value)) + '%';
        }
    });

    document.querySelectorAll('[data-print]').forEach(function (button) {
        button.addEventListener('click', function () {
            window.print();
        });
    });
}());
