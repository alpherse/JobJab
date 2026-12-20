"""Require a non-null MX. Retry inconclusive local DNS via Google DNS over HTTPS."""
import json
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode

import dns.exception
import dns.name
import dns.rdata
import dns.resolver

_cache = dns.resolver.LRUCache(max_size=1024)


class MailLookupUnavailable(Exception):
    """Neither resolver could give a reliable answer."""


def _https_mx(domain: str) -> bool:
    # Fixed endpoint, TLS verification, no redirects. Never send the local part.
    query = urlencode({"name": domain, "type": "MX"})
    conn = HTTPSConnection("dns.google", timeout=4)
    try:
        conn.request("GET", "/resolve?" + query, headers={"Accept": "application/dns-json"})
        response = conn.getresponse()
        if response.status != 200:
            raise MailLookupUnavailable
        data = json.loads(response.read(65536))
        if not isinstance(data, dict) or data.get("TC") is not False:
            raise MailLookupUnavailable
        question, = data["Question"]
        if question["type"] != 15 or question["name"].rstrip(".").lower() != domain:
            raise MailLookupUnavailable
        if data["Status"] == 3:  # NXDOMAIN
            return False
        if data["Status"] != 0:
            raise MailLookupUnavailable
        records = data.get("Answer", [])
        if not isinstance(records, list):
            raise MailLookupUnavailable
        for record in records:
            if record["type"] == 15:
                mx = dns.rdata.from_text("IN", "MX", record["data"])
                if mx.exchange != dns.name.root:
                    return True
        return False
    except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError,
            dns.exception.DNSException) as exc:
        raise MailLookupUnavailable from exc
    finally:
        conn.close()


def accepts_mail(domain: str) -> bool:
    # Input is the ASCII domain returned by email-validator.
    domain = domain.lower()
    if len(domain.rsplit(".", 1)[-1]) < 2:
        return False
    try:
        resolver = dns.resolver.Resolver()
        resolver.cache = _cache
        answer = resolver.resolve(domain, "MX", lifetime=2, search=False)
    except dns.resolver.NXDOMAIN:
        return False
    except (dns.exception.DNSException, OSError):
        # Some local resolvers return NOERROR with no MX records for every domain.
        return _https_mx(domain)
    return any(record.exchange != dns.name.root for record in answer)
