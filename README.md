# api_monitoring

Health monitor that checks a list of URLs on an interval and sends Slack alerts when services go down or recover.

## Configuration

Settings are read from `.env`.

| Variable | Description |
|---|---|
| `HEALTH_URLS_*` | Comma-separated URL groups, one line per group (e.g. `HEALTH_URLS_DATACULTR`, `HEALTH_URLS_ODYSSEY`). All groups are combined. `HEALTH_URLS` alone also works. Formats: `url`, `name=url`. |
| `CHECK_INTERVAL` | Seconds between check cycles (default `180`). |
| `SLACK_WEBHOOK_URL` | Slack incoming webhook URL. Leave blank to disable Slack alerts. |
| `BASIC_AUTH_USER` / `BASIC_AUTH_PASS` | Default credentials sent to every URL. |
| `ELASTIC_USER` / `ELASTIC_PASS` | Credentials for `elastic.odyssey.zone` URLs. |
| `KIBANA_SYSTEM_USER` / `KIBANA_SYSTEM_PASS` | Credentials for `elk.wrtual.in` URLs. |
| `NGINX_AUTH_USER` / `NGINX_AUTH_PASS` | Nginx/OpenResty `auth_basic` credentials (see below). |
| `NGINX_AUTH_URLS` | Optional. Comma-separated URLs or substrings that should get Nginx auth on the first request. |

## Nginx / OpenResty auth

Some services sit behind Nginx `auth_basic`. Without credentials they return:

```
HTTP        : 401
Body        : <html><head><title>401 Authorization Required</title></head>...
```

The monitor handles this in two ways:

1. **Matching URLs**: if a URL contains a value from `NGINX_AUTH_URLS`, the monitor sends `NGINX_AUTH_USER` / `NGINX_AUTH_PASS` on the first request.
2. **Any other URL**: if a request returns `401` and `NGINX_AUTH_USER` / `NGINX_AUTH_PASS` are set, the monitor retries the request once with those credentials.

### 1. Create the monitoring user on each Nginx/OpenResty server

Add the user to the `.htpasswd` file referenced by `auth_basic_user_file`. Use the same username and password on all servers.

```bash
# Add to an existing file (do NOT pass -c, that overwrites the file)
sudo htpasswd -b /etc/nginx/.htpasswd nginx-monitor 'YOUR_STRONG_PASSWORD'
```

Reload Nginx/OpenResty after changing the file if needed:

```bash
sudo nginx -s reload
```

You can also reuse an existing `.htpasswd` user, such as `BASIC_AUTH_USER`. In that case no extra Nginx variables are needed.

### 2. Add the credentials to `.env`

```env
NGINX_AUTH_USER=nginx-monitor
NGINX_AUTH_PASS=YOUR_STRONG_PASSWORD

# Optional: send Nginx auth on the first request for these URLs
# NGINX_AUTH_URLS=content.odyssey.zone/admin/
```

### 3. Restart the monitor

```bash
docker compose up -d --build
```

## Running with Docker

```bash
docker compose up -d --build
docker compose logs -f api-monitor
```

Logs are written to `./logs/health_api_monitor.log`.
