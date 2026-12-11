(function () {
    'use strict';
    var form = document.getElementById('loginForm');
    var button = form.querySelector('button[type="submit"]');
    var label = button.textContent;
    form.addEventListener('submit', function () {
        button.disabled = true;
        button.textContent = 'Signing in...';
        form.setAttribute('aria-busy', 'true');
    });
    window.addEventListener('pageshow', function () {
        button.disabled = false;
        button.textContent = label;
        form.removeAttribute('aria-busy');
    });
}());
