"""Tells the office about a hot enquiry or an unhappy customer straight away, in Slack or anything that takes the same message."""

import json
import logging
import os
import threading
import urllib.request

log = logging.getLogger("first-reply")
ADDRESS = os.environ.get("ALERT_WEBHOOK_URL", "")


def post(text):
    try:
        call = urllib.request.Request(
            ADDRESS, json.dumps({"text": text}).encode(), {"Content-Type": "application/json"}
        )
        urllib.request.urlopen(call, timeout=10).close()
    except (
        Exception
    ) as error:  # an alert that fails must not touch the enquiry. The address is a secret, so it isn't logged
        log.warning("The alert didn't go out: %s", type(error).__name__)


def send(text):
    text = (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )  # a name like "<!channel>" would be a command in Slack
    if ADDRESS:
        threading.Thread(target=post, args=(text[:500],), daemon=True).start()
