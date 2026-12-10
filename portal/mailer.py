"""Send the daily alert e-mail.

Preferred: a Google Apps Script web app (APPS_SCRIPT_URL + APPS_SCRIPT_TOKEN), see docs/apps_script_mailer.gs.
Fallback: normal SMTP (EMAIL_HOST ...). Returns (sent, error_text).
"""
import json
import os
import urllib.request


def send_alert_mail(subject, body, recipients):
    url, token = os.environ.get("APPS_SCRIPT_URL", ""), os.environ.get("APPS_SCRIPT_TOKEN", "")
    if url and token:
        payload = json.dumps({"token": token, "to": ",".join(recipients), "subject": subject, "body": body}).encode()
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:  # Apps Script answers with a redirect; urllib follows it
                text = resp.read(300).decode("utf-8", "replace")
        except Exception as exc:
            return False, str(exc)[:200]
        return ("ok" in text.lower()), (None if "ok" in text.lower() else text[:200])
    from django.core.mail import send_mail
    try:
        send_mail(subject, body, None, recipients, fail_silently=False)
        return True, None
    except Exception as exc:
        return False, str(exc)[:200]
