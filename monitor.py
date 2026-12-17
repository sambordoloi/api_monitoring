import json
import logging
import os
import time

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

load_dotenv()

# ----------------------------
# Configuration
# ----------------------------

# Combine HEALTH_URLS and any HEALTH_URLS_* groups (e.g. HEALTH_URLS_DATACULTR)
raw_urls = ",".join(
    value
    for key, value in os.environ.items()
    if key == "HEALTH_URLS" or key.startswith("HEALTH_URLS_")
)
SLACK_WEBHOOK = os.getenv("SLACK_WEBHOOK_URL", "").strip()
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "180"))

HEALTH_URLS = {}

for item in raw_urls.split(","):
    item = item.strip()

    if not item:
        continue

    # env:name=url
    if ":" in item and "=" in item:
        env, rest = item.split(":", 1)
        name, url = rest.split("=", 1)

        HEALTH_URLS.setdefault(env.strip(), {})[name.strip()] = url.strip()

    # name=url
    elif "=" in item:
        name, url = item.split("=", 1)
        HEALTH_URLS.setdefault("default", {})[name.strip()] = url.strip()

    # URL only
    else:
        HEALTH_URLS.setdefault("default", {})[item] = item

# ----------------------------
# Logging
# ----------------------------

os.makedirs("logs", exist_ok=True)

logger = logging.getLogger("health-monitor")
logger.setLevel(logging.INFO)

formatter = logging.Formatter(
    "%(asctime)s - %(levelname)s - %(message)s"
)

file_handler = logging.FileHandler("logs/health_api_monitor.log")
file_handler.setFormatter(formatter)

console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)

logger.addHandler(file_handler)
logger.addHandler(console_handler)

# ----------------------------
# Requests Session
# ----------------------------

session = requests.Session()

retry = Retry(
    total=3,
    connect=3,
    read=3,
    backoff_factor=1,
    status_forcelist=[500, 502, 503, 504],
    allowed_methods=["GET"]
)

adapter = HTTPAdapter(max_retries=retry)

session.mount("http://", adapter)
session.mount("https://", adapter)

# ----------------------------
# Runtime state
# ----------------------------

last_status = {}
failure_count = {}

FAILURE_THRESHOLD = 3


# ----------------------------
# Slack
# ----------------------------

def send_slack_alert(message):
    if not SLACK_WEBHOOK:
        return

    try:
        requests.post(
            SLACK_WEBHOOK,
            json={"text": message},
            timeout=10
        )
    except Exception as e:
        logger.error(f"Slack error: {e}")


# ----------------------------
# Health Check
# ----------------------------

def check_health(env, name, url):
    key = (env, name)

    start = time.time()

    try:
        BASIC_AUTH_USER = os.getenv("BASIC_AUTH_USER")
        BASIC_AUTH_PASS = os.getenv("BASIC_AUTH_PASS")
        NGINX_AUTH_USER = os.getenv("NGINX_AUTH_USER")
        NGINX_AUTH_PASS = os.getenv("NGINX_AUTH_PASS")
        NGINX_AUTH_URLS = [
            u.strip() for u in os.getenv("NGINX_AUTH_URLS", "").split(",") if u.strip()
        ]

        # Default credentials for all services
        auth_user = BASIC_AUTH_USER
        auth_pass = BASIC_AUTH_PASS

        # Use separate credentials for Elasticsearch / Kibana / explicit Nginx auth URLs
        if "elastic.odyssey.zone" in url:
            auth_user = os.getenv("ELASTIC_USER")
            auth_pass = os.getenv("ELASTIC_PASS")
        elif "elk.wrtual.in" in url:
            auth_user = os.getenv("KIBANA_SYSTEM_USER")
            auth_pass = os.getenv("KIBANA_SYSTEM_PASS")
        elif any(nginx_url in url for nginx_url in NGINX_AUTH_URLS):
            auth_user = NGINX_AUTH_USER
            auth_pass = NGINX_AUTH_PASS

        auth = (auth_user, auth_pass) if auth_user and auth_pass else None

        response = session.get(
            url,
            timeout=(5, 10),
            auth=auth
        )

        # Fallback to Nginx Basic Auth on 401 if dedicated Nginx credentials are configured
        if (
            response.status_code == 401
            and NGINX_AUTH_USER
            and NGINX_AUTH_PASS
            and auth != (NGINX_AUTH_USER, NGINX_AUTH_PASS)
        ):
            response = session.get(
                url,
                timeout=(5, 10),
                auth=(NGINX_AUTH_USER, NGINX_AUTH_PASS)
            )

        elapsed = round(time.time() - start, 2)

        body = response.text.strip()

        body_json = {}

        try:
            body_json = response.json()
        except Exception:
            pass

        healthy = (
            response.status_code == 200
            or (
                response.status_code == 404
                and body_json.get("message") == "Not Found"
            )
        )

        if healthy:

            logger.info(
                f"✅ [{env}] {name} "
                f"{response.status_code} "
                f"{elapsed}s "
                f"{url}"
            )

            failure_count[key] = 0

            if last_status.get(key) in ("down", "error"):
                msg = (
                    f"🎉 RECOVERED\n"
                    f"Environment : {env}\n"
                    f"Service     : {name}\n"
                    f"URL         : {url}\n"
                    f"Status      : {response.status_code}\n"
                    f"Response    : {elapsed}s"
                )

                logger.info(msg)
                send_slack_alert(msg)

            last_status[key] = "up"

            return

        # HTTP failure

        failure_count[key] = failure_count.get(key, 0) + 1

        logger.warning(
            f"[{env}] {name} "
            f"returned HTTP {response.status_code} "
            f"(attempt {failure_count[key]}/{FAILURE_THRESHOLD})"
        )

        if failure_count[key] >= FAILURE_THRESHOLD:

            snippet = body[:300].replace("\n", " ")

            msg = (
                f"🚨 API DOWN\n"
                f"Environment : {env}\n"
                f"Service     : {name}\n"
                f"URL         : {url}\n"
                f"HTTP        : {response.status_code}\n"
                f"Response    : {elapsed}s\n"
                f"Body        : {snippet}"
            )

            if last_status.get(key) != "down":
                send_slack_alert(msg)

            last_status[key] = "down"

    except requests.exceptions.RequestException as e:

        failure_count[key] = failure_count.get(key, 0) + 1

        logger.warning(
            f"[{env}] {name} "
            f"{type(e).__name__} "
            f"(attempt {failure_count[key]}/{FAILURE_THRESHOLD})"
        )

        if failure_count[key] >= FAILURE_THRESHOLD:

            msg = (
                f"🔥 API UNREACHABLE\n"
                f"Environment : {env}\n"
                f"Service     : {name}\n"
                f"URL         : {url}\n"
                f"Error       : {type(e).__name__}\n"
                f"Details     : {e}"
            )

            logger.error(msg)

            if last_status.get(key) != "error":
                send_slack_alert(msg)

            last_status[key] = "error"


# ----------------------------
# Monitor Loop
# ----------------------------

def monitor():

    logger.info("Health Monitor Started")

    while True:

        for env, services in HEALTH_URLS.items():

            for name, url in services.items():

                check_health(env, name, url)

        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    monitor()
