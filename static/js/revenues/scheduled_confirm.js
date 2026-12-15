/**
 * Pede confirmação antes de enviar formulários marcados com a classe
 * "js-confirm" (cancelar, excluir, desfazer recebimento).
 * A mensagem vem do atributo data-confirm. JavaScript puro (AGENTS.md).
 */
(function () {
    'use strict';

    document.querySelectorAll('form.js-confirm').forEach(function (form) {
        form.addEventListener('submit', function (event) {
            var message = form.getAttribute('data-confirm') || 'Confirmar esta ação?';
            if (!window.confirm(message)) {
                event.preventDefault();
            }
        });
    });
})();
