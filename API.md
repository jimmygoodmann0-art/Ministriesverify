# Verification API v1

Base URL: `https://verify.yourdomain.gov/api/v1/`
Auth: `Authorization: Bearer <api key>` (keys are created by a superuser in Django admin > API keys; shown once).
Each key belongs to one ministry and only sees that ministry's documents. Limit: 120 requests/minute per IP.

## List your document types
    curl -H "Authorization: Bearer $KEY" https://verify.yourdomain.gov/api/v1/document-types/

## Issue a document
    curl -X POST https://verify.yourdomain.gov/api/v1/documents/ \
      -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
      -d '{
            "doc_type": "Business Permit",
            "holder_name": "Abdullaahi Axmed Cali",
            "data": {"plot_no": "A-14"},
            "external_ref": "PERMIT-2026-0001",
            "photo_base64": "<optional JPEG/PNG/WebP, max 3 MB>"
          }'

- `201` created (or `200` if that `external_ref` already exists: safe to retry).
- Without `auto_approve` the document is a DRAFT until an approver approves it in the portal.
  With `auto_approve` it is VALID immediately and `verify_url` / `pdf_url` are returned.
- Response example:

      {"id": "9b2e...", "status": "VALID", "doc_type": "Business Permit", "holder_name": "...",
       "external_ref": "PERMIT-2026-0001", "issued_at": "...", "expires_at": "...",
       "verify_url": "https://verify.yourdomain.gov/v/...", "pdf_url": "https://.../pdf/"}

- Errors: `400` bad request, `401` bad key, `422` validation (`{"error":"validation_failed","fields":{...}}`), `429` rate limit.

## Check status
    GET /api/v1/documents/<id>/

## Download the issued PDF (includes the QR)
    GET /api/v1/documents/<id>/pdf/

## Revoke (key must have "can revoke")
    curl -X POST .../api/v1/documents/<id>/revoke/ -H "Authorization: Bearer $KEY" \
      -H "Content-Type: application/json" -d '{"reason": "Reported lost"}'

## Webhooks (events pushed to your system)
A superuser registers your endpoint in Django admin > Webhooks and gives you a signing secret (shown once).
Events: `document.issued`, `document.revoked`, `document.superseded`, `report.created` (empty list = all).

Your endpoint receives `POST` with JSON:

    {"event": "document.issued", "delivery_id": 12, "created": "...", "data": {"id": "...", "status": "VALID",
      "doc_type": "...", "holder_name": "...", "external_ref": "...", "verify_url": "..."}}

Headers: `X-Webhook-Event`, `X-Webhook-Id`, `X-Webhook-Timestamp`, `X-Webhook-Signature: sha256=<hex>`.
Verify: `HMAC_SHA256(secret, timestamp + "." + raw_body)` must equal the signature, and the timestamp should be
within a few minutes. Reply with any 2xx within 8 seconds. Failed deliveries are retried (immediately, after 4 s,
after 20 s) and then marked failed (an admin can retry). Your URL must be https and publicly reachable.
Use `X-Webhook-Id` to ignore duplicates.
