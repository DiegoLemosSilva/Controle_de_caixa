(function () {
    var KEY = 'sb-mini';
    var root = document.documentElement;

    try {
        if (window.localStorage.getItem(KEY) === '1') {
            root.classList.add('sb-mini');
        }
    } catch (error) {
        /* armazenamento indisponível: segue expandida */
    }

    document.addEventListener('DOMContentLoaded', function () {
        var button = document.querySelector('[data-sidebar-toggle]');
        if (!button) {
            return;
        }
        button.setAttribute('aria-expanded', String(!root.classList.contains('sb-mini')));
        button.addEventListener('click', function () {
            var mini = root.classList.toggle('sb-mini');
            button.setAttribute('aria-expanded', String(!mini));
            try {
                window.localStorage.setItem(KEY, mini ? '1' : '0');
            } catch (error) {
                /* ignora */
            }
        });
    });
})();
