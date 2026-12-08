class ProxyRemoteAddrMiddleware:
    """Behind Render's proxy REMOTE_ADDR is the proxy, which would put every visitor in one
    rate-limit bucket and log the wrong IP. Take the real client IP from X-Forwarded-For,
    counting TRUSTED_PROXY_HOPS entries from the right (proxies append; the left side can be spoofed).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        if xff:
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            hops = settings.TRUSTED_PROXY_HOPS
            if len(parts) >= hops:
                request.META["REMOTE_ADDR"] = parts[-hops]
        return self.get_response(request)
