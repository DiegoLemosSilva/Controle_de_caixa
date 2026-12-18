(function () {
    'use strict';

    var sheetEl = document.getElementById('editDaySheet');
    var cards = document.querySelectorAll('.js-edit-day-card');

    /* Sheet de edição conjunta (receita e gastos do dia) */
    if (sheetEl && cards.length && window.bootstrap) {
        var sheet = bootstrap.Offcanvas.getOrCreateInstance(sheetEl);
        var revenueInput = document.getElementById('edit-day-revenue');

        cards.forEach(function (card) {
            card.addEventListener('click', function () {
                document.getElementById('edit-day-date').value = card.dataset.date;
                revenueInput.value = card.dataset.revenuePlanned;
                document.getElementById('edit-day-expenses').value = card.dataset.expensesPlanned;
                document.getElementById('edit-day-title').textContent =
                    'Previsão de ' + card.dataset.dateDisplay;
                sheet.show();
            });
        });

        sheetEl.addEventListener('shown.bs.offcanvas', function () {
            revenueInput.focus();
            revenueInput.select();
        });
    }

    /* Filtros por chips */
    var chips = document.querySelectorAll('.pl-filter-chip');
    chips.forEach(function (chip) {
        chip.addEventListener('click', function () {
            chips.forEach(function (c) { c.classList.remove('pl-filter-chip--active'); });
            chip.classList.add('pl-filter-chip--active');
            var filter = chip.dataset.filter;
            cards.forEach(function (card) {
                card.hidden = filter !== 'all' && card.dataset[filter] !== '1';
            });
        });
    });

    /* Rola suavemente até o dia de hoje (mês atual, visão diária) */
    var today = document.getElementById('pl-today');
    if (today) {
        var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        window.requestAnimationFrame(function () {
            today.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'center' });
        });
    }
})();
