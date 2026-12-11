(function ($) {
    'use strict';
    var element = $('#employeeTable');
    var region = $('#employeeTableRegion');
    var status = $('#employeeTableStatus');
    var url = element.attr('data-source');
    var owner = element.attr('data-owner') === 'true';
    var titles = ['Bill Number', 'Employee Name', 'Product Name', 'Product Description', 'Quantity', 'Delivery Date'];
    if (owner) titles.push('Amount');
    var table;
    var searchTimer;

    function failure() {
        region.attr('aria-busy', 'false').find('.dataTables_processing').hide();
        status.empty().show().append(document.createTextNode('Unable to load the employee report. '))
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
                dataSrc: function (result) {
                    status.hide();
                    region.attr('aria-busy', 'false').find('.data-table-pending').removeClass('data-table-pending');
                    return result.data;
                },
                error: failure
            },
            columns: titles.map(function (title, index) {
                return {render: $.fn.dataTable.render.text(), className: index === 4 || index === 6 ? 'text-end' : ''};
            }),
            dom: '<"search-container d-flex align-items-center flex-wrap gap-2"B>rt<"bottom"ip>',
            buttons: ['excelHtml5', 'pdfHtml5'].map(function (format) {
                var excel = format === 'excelHtml5';
                return {
                    extend: format,
                    className: 'btn btn-sm ' + (excel ? 'btn-success' : 'btn-danger'),
                    text: '<i class="fa ' + (excel ? 'fa-file-excel' : 'fa-file-pdf') + '" title="Export to ' + (excel ? 'Excel' : 'PDF') + '"></i>',
                    action: function (event, api, button) {
                        window.TailorExports.allRows(format, api, button, url, titles, {firstColumn: 0});
                    }
                };
            }),
            language: {
                emptyTable: 'No products are available for this report.',
                zeroRecords: 'No products match your search.',
                processing: 'Loading employee report...',
                paginate: {previous: '<i class="fa fa-angle-left"></i>', next: '<i class="fa fa-angle-right"></i>'}
            },
            order: [],
            pagingType: 'simple',
            scrollX: true,
            autoWidth: false,
            initComplete: function () {
                region.find('.data-table-pending').removeClass('data-table-pending');
            }
        });
        $('<input type="search" id="reportSearch" class="form-control" style="width:250px" placeholder="Search here..." aria-label="Search employee report">')
            .prependTo(region.find('.search-container')).on('input', function () {
                var value = this.value;
                clearTimeout(searchTimer);
                searchTimer = setTimeout(function () { table.search(value).draw(); }, 300);
            });
        element.on('preXhr.dt', function () { region.attr('aria-busy', 'true'); });
    });
}(jQuery));
