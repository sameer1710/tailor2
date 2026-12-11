# Browser dependencies

These files are served locally so table startup does not depend on third-party CDN connections.
Versioned vendor URLs receive immutable caching. Change the URL whenever replacing a dependency.
License files are included beside each dependency; pdfmake's Roboto font license is also included.

| Dependency | Version | Distribution source |
| --- | --- | --- |
| jQuery | 3.6.4 | npm `jquery`, via jsDelivr |
| DataTables | 1.13.6 | npm `datatables.net` / `datatables.net-dt`, via jsDelivr |
| DataTables Responsive | 2.5.0 | npm `datatables.net-responsive` / `datatables.net-responsive-dt`, via jsDelivr |
| DataTables Buttons | 2.4.1 | npm `datatables.net-buttons` / `datatables.net-buttons-dt`, via jsDelivr |
| Flatpickr | 4.6.13 | npm `flatpickr`, via jsDelivr |
| Font Awesome Free | 6.6.0 | npm `@fortawesome/fontawesome-free`, via jsDelivr |
| Lato | @fontsource/lato 5.1.1 | npm `@fontsource/lato`, via jsDelivr; local `fonts.css` uses font-display: swap |
| JSZip | 3.10.1 | cdnjs |
| pdfmake and bundled Roboto fonts | 0.2.7 | cdnjs |

JSZip, pdfmake, Roboto export fonts, and Buttons HTML5 load only when an export is requested.
`table-exports.js` provides deferred export buttons and exports all matching server-side rows.
