# Loading and deployment checks

Bill Master, Client Master, and Employee Report fetch one page at a time. Bill filtering, searching, sorting,
and totals run in the database. Bill totals cover the current filters; export buttons fetch
every matching record, including rows outside the visible page, only on request.
Bill Master and Employee Report contain no initial data rows and paint their loading messages before table scripts run.
Employee Report restricts employees to their own assigned products; amounts are included only for owners,
including when searching, sorting, or exporting. Employee login redirects to this paged report.

Browser dependencies are pinned in `tailor/static/vendor/` and served from the application.
The large Excel/PDF dependencies load only when exporting. Vendor assets use immutable cache
headers; change their versioned URL when updating them. Application scripts keep normal
WhiteNoise caching so deployments can update them. Django 5.1 uses `STORAGES`, rather than
the removed `STATICFILES_STORAGE` setting, to produce compressed static files.

## Deploy

Deploy the whole change, including all new files under `static/vendor/`, the middleware,
the new bill data route, templates, and scripts. In the active server environment:

```bash
python manage.py check
python manage.py test api importer
python manage.py collectstatic --noinput
sudo systemctl restart tailor_api.service
```

No database migration is required for these changes. The production datacubenx deployment
uses `tailor_api.service` and project folder `/var/www/taxporium/tailor/tailor2/tailor`.
The separate, older zacoinfotech deployment uses `tailor.service`; use the service belonging
to the hostname being deployed. Check the exact public hostname being used: separate
hostnames may route to separate deployments.

For production, set `DJANGO_DEBUG=false` in the application service environment. For systemd,
run `sudo systemctl edit tailor_api.service` and add:

```ini
[Service]
Environment=DJANGO_DEBUG=false
```

Then run `sudo systemctl daemon-reload` and restart that application service.
The default remains debug mode for existing local development setups.
If Nginx serves static files directly, its location must point to this deployment's
`staticfiles` directory; its compression and caching configuration governs those responses.

## Measure remaining login delays

In browser developer tools, open Network, submit the login form once, and inspect the POST
response followed by the destination HTML and its table data request. `Server-Timing` includes:

- `app`: total processing in Django, including session persistence.
- `db`: cumulative SQL execution time and query count on the default database.
- `auth`: authentication time, reported on the login POST only.

`auth` includes database lookup and password verification; it overlaps with `app` and `db`.
Database connection establishment and upstream queuing/network time are not counted in `db`.
Do not add these durations together. A request with high TTFB but low `app` time needs
investigation of the proxy, worker queuing, networking, or the host rather than the view.

Requests taking at least one second emit a `Slow request ...` warning with those timings.
They omit credentials, SQL text, request bodies, and query strings. Read them with:

```bash
sudo journalctl -u tailor_api.service --since '10 minutes ago' --no-pager
```

Password verification retains Django's configured password hashing. Use the measurements to
identify CPU contention or database delays before changing server capacity or connection settings.

For a server-side comparison without submitting any real password, run:

```bash
python manage.py diagnose_loading --samples 3
```

This read-only command reports database connection establishment, trivial SQL latency, the
SQLite journal mode (when applicable), and a synthetic password verification benchmark using
the configured hasher. It changes no database records and prints no connection credentials.
If password verification itself takes several seconds, inspect host CPU contention. If database
connection time or SQL is slow, investigate that path. These measurements complement live login
timings; they do not measure proxy queues or networking between the browser and the server.

Optionally measure company-scoped page views with an existing account:

```bash
python manage.py diagnose_loading --samples 3 --username YOUR_USERNAME
```

This also measures the bounded report data requests, with the chosen user preloaded. It does
not log that user in, change their password, update `last_login`, or write a session. An employee
account profiles only Employee Report; an owner account can also profile Client and Bill pages.

## Local validation

Regression tests cover paging, combined date/status/search filtering, numeric and date sorting,
matching totals, exports, company boundaries, and timing headers. Browser validation uses a
temporary in-memory database and covers real login, delayed-script initial rendering, lazy
exports, receipt popups after paging, and network retry. Production timings must be measured
after deployment; local benchmark numbers do not measure production infrastructure.
