import requests
import time
import logging
import os
import json
from dotenv import load_dotenv

# Load .env
load_dotenv()

# Read configs
raw_urls = os.getenv("HEALTH_URLS", "")
HEALTH_URLS = {}

for item in raw_urls.split(","):
    item = item.strip()
    if not item:
        continue

    # Format: env:name=url
    if ":" in item and "=" in item:
        env, rest = item.split(":", 1)
        name, url = rest.split("=", 1)
        env, name, url = env.strip(), name.strip(), url.strip()
        if env not in HEALTH_URLS:
            HEALTH_URLS[env] = {}
        HEALTH_URLS[env][name] = url
    elif "=" in item:
        # fallback: name=url
        name, url = item.split("=", 1)
        name, url = name.strip(), url.strip()
        if "default" not in HEALTH_URLS:
            HEALTH_URLS["default"] = {}
        HEALTH_URLS["default"][name] = url
    else:
        # fallback: just URL
        if "default" not in HEALTH_URLS:
            HEALTH_URLS["default"] = {}
        HEALTH_URLS["default"][item] = item

SLACK_WEBHOOK = os.getenv("SLACK_WEBHOOK_URL", "").strip()
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "60"))

# Logging setup
logger = logging.getLogger()
logger.setLevel(logging.INFO)
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")

log_file_path = "logs/health_api_monitor.log"
os.makedirs(os.path.dirname(log_file_path), exist_ok=True)
file_handler = logging.FileHandler(log_file_path)
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)
logger.addHandler(console_handler)

last_status = {}


def send_slack_alert(message: str):
    if not SLACK_WEBHOOK:
        return
    try:
        requests.post(SLACK_WEBHOOK, json={"text": message}, timeout=10)
    except Exception as e:
        logger.error(f"Failed to send Slack alert: {e}")



def check_health(env: str, name: str, url: str):
    try:
        response = requests.get(url, timeout=10)
        logger.debug(f"Calling requests.get with URL: {url}")

        key = (env, name)  # unique identifier per service

        # Try to parse JSON body
        body_text = response.text.strip()
        body_json = {}
        try:
            body_json = response.json()
        except json.JSONDecodeError:
            pass

        # 🟢 Case 1: Healthy (either 200 OK, or known 404 JSON with message "Not Found")
        if (
            response.status_code == 200
            or (response.status_code == 404 and body_json.get("message") == "Not Found")
        ):
            logger.info(f"✅ [{env}] {name} {url} is reachable ({response.status_code})")

            if last_status.get(key) in ("down", "error"):
                msg = f"🎉 [{env}] {name} {url} recovered and is reachable ({response.status_code})"
                logger.info(msg)
                send_slack_alert(msg)

            last_status[key] = "up"

        # 🔴 Case 2: Other errors
        else:
            snippet = body_text[:200].replace("\n", " ")
            extra_msg = "VCHECK API DOWN,Please restart openresty on instance_id: i-09cc60d0a05334e07"
            msg = f"❌ [{env}] {name} {url} returned {response.status_code} - {snippet}"
            logger.error(msg)

            if last_status.get(key) != "down":
                send_slack_alert(msg)

            last_status[key] = "down"

    except requests.exceptions.RequestException as e:
        msg = f"🔥 [{env}] {name} {url} unreachable! Error: {e}"
        logger.critical(msg)
        key = (env, name)

        if last_status.get(key) != "error":
            send_slack_alert(msg)

        last_status[key] = "error"


def monitor():
    logger.info("🚀 Starting health API monitor...")
    while True:
        for env, services in HEALTH_URLS.items():
            for name, url in services.items():
                check_health(env, name, url)  # ✅ only url goes here
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    monitor()


