(function () {
    'use strict';

    var panelElement = document.getElementById('projDetail');
    var body = document.getElementById('projDetailBody');
    var title = document.getElementById('projDetailTitle');
    if (!panelElement || !body || !title || typeof bootstrap === 'undefined') {
        return;
    }

    var panel = bootstrap.Offcanvas.getOrCreateInstance(panelElement);
    var lastTrigger = null;

    document.querySelectorAll('[data-proj-day]').forEach(function (button) {
        button.addEventListener('click', function () {
            var template = document.getElementById(button.getAttribute('data-proj-day'));
            if (!template) {
                return;
            }
            lastTrigger = button;
            title.textContent = button.getAttribute('data-proj-title') || 'Detalhes do dia';
            body.replaceChildren(template.content.cloneNode(true));
            panel.show();
        });
    });

    panelElement.addEventListener('hidden.bs.offcanvas', function () {
        if (lastTrigger) {
            lastTrigger.focus();
        }
    });
})();
