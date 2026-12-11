(function ($) {
    'use strict';
    var config = document.getElementById('tableExportAssets').dataset;
    var pendingScripts = {};

    function script(url) {
        if (!pendingScripts[url]) {
            pendingScripts[url] = new Promise(function (resolve, reject) {
                var element = document.createElement('script');
                element.src = url;
                element.onload = resolve;
                element.onerror = function () {
                    element.remove();
                    delete pendingScripts[url];
                    reject(new Error('Unable to load export tools. Please try again.'));
                };
                document.head.appendChild(element);
            });
        }
        return pendingScripts[url];
    }

    async function ensure(format) {
        if (format === 'excelHtml5') {
            await script(config.zip);
        } else {
            await script(config.pdf);
            await script(config.fonts);
        }
        await script(config.html5);
    }

    function busy(button, value) {
        $(button).prop('disabled', value).attr('aria-busy', String(value));
    }

    ['excelHtml5', 'pdfHtml5'].forEach(function (format) {
        // Buttons can be visible before the large export libraries are downloaded.
        $.fn.dataTable.ext.buttons[format] = {
            className: format === 'excelHtml5' ? 'buttons-excel buttons-html5' : 'buttons-pdf buttons-html5',
            text: format === 'excelHtml5' ? 'Excel' : 'PDF',
            action: async function (event, table, button, options) {
                busy(button, true);
                try {
                    await ensure(format);
                    var definition = $.fn.dataTable.ext.buttons[format];
                    definition.action.call(this, event, table, button, $.extend(true, {}, definition, options));
                } catch (error) {
                    window.alert(error.message);
                } finally {
                    busy(button, false);
                }
            }
        };
    });

    window.TailorExports = {
        allRows: async function (format, table, button, url, titles, options) {
            options = options || {};
            var firstColumn = options.firstColumn === undefined ? 1 : options.firstColumn;
            var params = $.extend(true, {}, table.ajax.params(), {export: '1'});
            var container;
            busy(button, true);
            try {
                var results = await Promise.all([ensure(format), $.getJSON(url, params)]);
                var result = results[1];
                container = $('<div hidden>').appendTo(document.body);
                var exportTable = $('<table>').appendTo(container).DataTable({
                    data: result.data.map(function (row) { return row.slice(firstColumn); }),
                    columns: titles.map(function (title) {
                        return {title: title, render: $.fn.dataTable.render.text()};
                    }),
                    deferRender: true,
                    order: [],
                    dom: 'B',
                    buttons: [{extend: format}]
                });
                exportTable.on('buttons-processing.dt', function (event, processing) {
                    if (!processing) {
                        setTimeout(function () {
                            exportTable.destroy();
                            container.remove();
                        }, 0);
                    }
                });
                exportTable.button(0).trigger();
            } catch (error) {
                if (container) container.remove();
                window.alert('Unable to export records. Please try again.');
            } finally {
                busy(button, false);
            }
        }
    };
}(jQuery));
