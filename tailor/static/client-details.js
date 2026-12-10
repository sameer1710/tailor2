(function () {
    'use strict';
    var modal = document.getElementById('clientDetailModal');
    var content = modal.querySelector('.modal-content');
    var pending;
    var url;

    function loadDetails() {
        if (pending) pending.abort();
        content.innerHTML = '<div class="modal-header">' +
            '<h1 class="modal-title fs-5" id="clientDetailModalLabel">Client details</h1>' +
            '<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>' +
            '</div><div class="modal-body" role="status">Loading details...</div>';
        var controller = new AbortController();
        pending = controller;
        fetch(url, {signal: controller.signal, credentials: 'same-origin'})
            .then(function (response) {
                if (!response.ok || response.redirected) throw new Error('Details unavailable');
                return response.text();
            })
            .then(function (html) {
                if (pending === controller) content.innerHTML = html;
            })
            .catch(function (error) {
                if (error.name !== 'AbortError' && pending === controller) {
                    content.querySelector('.modal-body').innerHTML =
                        '<p role="alert">Unable to load client details. Please try again.</p>' +
                        '<button type="button" class="btn btn-primary" data-retry-details>Retry</button>';
                }
            });
    }

    modal.addEventListener('show.bs.modal', function (event) {
        url = event.relatedTarget.getAttribute('data-detail-url');
        loadDetails();
    });
    modal.addEventListener('hide.bs.modal', function () {
        if (pending) pending.abort();
        pending = null;
    });
    modal.addEventListener('hidden.bs.modal', function () { content.innerHTML = ''; });
    modal.addEventListener('click', function (event) {
        if (event.target.closest('[data-retry-details]')) loadDetails();
    });
}());
