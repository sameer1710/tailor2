(function ($) {
    'use strict';
    var element = $('#billTable');
    var url = element.attr('data-source');
    var status = $('#billTableStatus');
    var region = $('#billTableRegion');
    var searchTimer;
    var table;

    function showFailure() {
        region.attr('aria-busy', 'false');
        region.find('.dataTables_processing').hide();
        status.empty().show().append(document.createTextNode('Unable to load bills. '))
            .append($('<button type="button" class="btn btn-sm btn-primary">Retry</button>').on('click', function () {
                table.ajax.reload();
            }));
    }

    $(function () {
        table = element.DataTable({
            processing: true,
            serverSide: true,
            deferRender: true,
            ajax: {
                url: url,
                data: function (params) {
                    params.status = $('#statusFilter').val() || '';
                    params.from_date = $('#fromDate').val() || '';
                    params.to_date = $('#toDate').val() || '';
                },
                dataSrc: function (result) {
                    Object.keys(result.totals).forEach(function (key) {
                        $('[data-total="' + key + '"]').text(result.totals[key]);
                    });
                    status.hide();
                    region.attr('aria-busy', 'false');
                    region.find('.data-table-pending').removeClass('data-table-pending');
                    return result.data;
                },
                error: showFailure
            },
            columns: [
                {orderable: false, searchable: false, className: 'd-flex pt-2 justify-content-evenly align-items-center'},
                {render: $.fn.dataTable.render.text()},
                {render: $.fn.dataTable.render.text()},
                {render: $.fn.dataTable.render.text()},
                {render: $.fn.dataTable.render.text()},
                {render: $.fn.dataTable.render.text(), className: 'text-end pe-4'},
                {render: $.fn.dataTable.render.text(), className: 'text-end pe-4'},
                {render: $.fn.dataTable.render.text(), className: 'text-end pe-4'}
            ],
            dom: '<"top d-flex justify-content-between"><"search-container d-flex align-items-center flex-wrap gap-2"B>rt<"bottom"ip>',
            buttons: ['excelHtml5', 'pdfHtml5'].map(function (format) {
                var excel = format === 'excelHtml5';
                return {
                    extend: format,
                    className: 'btn btn-sm ' + (excel ? 'btn-success' : 'btn-danger'),
                    text: '<i class="fa ' + (excel ? 'fa-file-excel' : 'fa-file-pdf') + '" title="Export to ' + (excel ? 'Excel' : 'PDF') + '"></i>',
                    action: function (event, api, button) {
                        window.TailorExports.allRows(format, api, button, url,
                            ['Bill Number', 'Client Name', 'Bill Date', 'Delivery Date', 'Total Amount', 'Amount Received', 'Balance Receivable']);
                    }
                };
            }),
            language: {
                emptyTable: 'No bills have been created yet.',
                zeroRecords: 'No bills match these filters.',
                processing: 'Loading bills...',
                paginate: {previous: '<i class="fa fa-angle-left"></i>', next: '<i class="fa fa-angle-right"></i>'}
            },
            order: [],
            pagingType: 'simple',
            scrollX: true,
            autoWidth: false,
            initComplete: function () { region.find('.data-table-pending').removeClass('data-table-pending'); }
        });

        var controls = $('<div class="d-flex flex-wrap gap-2">').prependTo(region.find('.search-container'));
        controls.append('<input type="search" id="globalSearch" class="form-control" style="width:250px" placeholder="Search here..." aria-label="Search bills">');
        controls.append('<select id="statusFilter" class="form-select" style="width:150px" aria-label="Bill status"><option value="">All Bills</option><option value="outstanding">Outstanding</option></select>');
        controls.append('<input type="text" id="fromDate" class="form-control" style="width:150px" placeholder="From Date" aria-label="From bill date">');
        controls.append('<input type="text" id="toDate" class="form-control" style="width:150px" placeholder="To Date" aria-label="To bill date">');
        controls.append('<button type="button" id="clearDates" class="btn btn-outline-secondary btn-sm">Clear dates</button>');
        ['#fromDate', '#toDate'].forEach(function (selector) {
            flatpickr(selector, {dateFormat: 'd-m-Y', allowInput: true, onChange: function () { table.draw(); }});
        });
        $('#clearDates').on('click', function () {
            document.getElementById('fromDate')._flatpickr.clear(false);
            document.getElementById('toDate')._flatpickr.clear(false);
            table.draw();
        });
        $('#statusFilter').on('change', function () { table.draw(); });
        $('#globalSearch').on('input', function () {
            var value = this.value;
            clearTimeout(searchTimer);
            searchTimer = setTimeout(function () { table.search(value).draw(); }, 300);
        });
        element.on('preXhr.dt', function () { region.attr('aria-busy', 'true'); });
    });

    var modal = document.getElementById('advancesModal');
    var pending;
    modal.addEventListener('show.bs.modal', function (event) {
        if (pending) pending.abort();
        var button = event.relatedTarget;
        $('#billNumber').text(button.dataset.billNumber);
        $('#totalAmount').text(button.dataset.billTotalbill);
        $('#balance').text(button.dataset.billBalance);
        var body = $('#advancesTableBody').empty();
        function message(text) {
            body.empty().append($('<tr>').append($('<td colspan="4" class="text-center">').text(text)));
        }
        message('Loading advances...');
        var controller = new AbortController();
        pending = controller;
        fetch(button.dataset.advancesUrl, {signal: controller.signal, credentials: 'same-origin'})
            .then(function (response) {
                if (!response.ok || response.redirected) throw new Error('Unable to load advances');
                return response.json();
            })
            .then(function (result) {
                if (pending !== controller) return;
                if (!result.advances.length) { message('No advances found for this bill.'); return; }
                body.empty();
                result.advances.forEach(function (advance) {
                    var row = $('<tr>');
                    [advance.receipt_ref_no || 'N/A', advance.receipt_type || 'N/A',
                        advance.receipt_date || 'N/A', advance.amount_received || '0.00'].forEach(function (value) {
                        row.append($('<td>').text(value));
                    });
                    body.append(row);
                });
            })
            .catch(function (error) {
                if (error.name !== 'AbortError' && pending === controller) message('Failed to load advances. Please reopen this dialog to retry.');
            });
    });
    modal.addEventListener('hide.bs.modal', function () {
        if (pending) pending.abort();
        pending = null;
    });
}(jQuery));
