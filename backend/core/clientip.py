"""
The visitor's real IP address, for rate limits and logs.

Request path in production:  visitor -> (Cloudflare, if the API hostname is proxied) -> Caddy -> gunicorn.
- Caddy adds the address that connected to it as the last X-Forwarded-For entry (it ignores any
  X-Forwarded-For the visitor sends, so that entry cannot be faked).
- If that address is one of Cloudflare's, the visitor's own address is in CF-Connecting-IP.
  It is used ONLY then: anyone connecting directly cannot fake it.
Without this, every visitor behind the same Cloudflare server would share one login limit.
"""
import ipaddress

from django.conf import settings

# https://www.cloudflare.com/ips/ (override with CLOUDFLARE_IP_RANGES in .env if Cloudflare adds ranges)
DEFAULT_CLOUDFLARE_RANGES = (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
    "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
    "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
    "2a06:98c0::/29", "2c0f:f248::/32",
)


def _nets():
    ranges = getattr(settings, "CLOUDFLARE_IP_RANGES", None) or DEFAULT_CLOUDFLARE_RANGES
    return [ipaddress.ip_network(r.strip(), strict=False) for r in ranges if r.strip()]


_CF = None


def _ip(value):
    try:
        return ipaddress.ip_address((value or "").strip())
    except ValueError:
        return None


def is_cloudflare(ip):
    global _CF
    if _CF is None:
        _CF = _nets()
    return ip is not None and any(ip in n for n in _CF)


def real_client_ip(meta):
    remote = _ip(meta.get("REMOTE_ADDR"))
    hop = remote
    # Only our own proxy (Caddy, on the private Docker network) may tell us who connected to it.
    if remote is not None and (remote.is_private or remote.is_loopback):
        entries = [e for e in (meta.get("HTTP_X_FORWARDED_FOR") or "").split(",") if e.strip()]
        last = _ip(entries[-1]) if entries else None
        if last is not None:
            hop = last
    if is_cloudflare(hop):
        cf = _ip(meta.get("HTTP_CF_CONNECTING_IP"))
        if cf is not None:
            return str(cf)
    return str(hop) if hop is not None else (meta.get("REMOTE_ADDR") or "")


class RealClientIPMiddleware:
    """Put the real visitor IP in REMOTE_ADDR (DRF rate limits use it, with NUM_PROXIES = 0)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.META["REMOTE_ADDR"] = real_client_ip(request.META)
        request.META.pop("HTTP_X_FORWARDED_FOR", None)  # already used; nothing later may trust it again
        return self.get_response(request)
