"""Run from the project root with python -m unittest discover -s .github/scripts -p mail_domain_test.py"""
import json
import unittest
from unittest.mock import patch

import dns.rdata
import dns.resolver

from app.mail_domain import MailLookupUnavailable, accepts_mail


@patch("app.mail_domain.HTTPSConnection")
@patch("dns.resolver.Resolver.resolve")
class MailDomainTests(unittest.TestCase):
    def test_local(self, resolve, https):
        self.assertFalse(accepts_mail("yandex.r"))
        resolve.assert_not_called()
        resolve.return_value = [dns.rdata.from_text("IN", "MX", "10 mx.yandex.ru.")]
        self.assertTrue(accepts_mail("yandex.ru"))
        resolve.return_value = [dns.rdata.from_text("IN", "MX", "0 .")]
        self.assertFalse(accepts_mail("example.com"))
        resolve.side_effect = dns.resolver.NXDOMAIN()
        self.assertFalse(accepts_mail("missing.ru"))
        https.assert_not_called()

    def test_fallback(self, resolve, https):
        response = https.return_value.getresponse.return_value
        response.status = 200
        for reason in (dns.resolver.NoAnswer(), dns.resolver.LifetimeTimeout()):
            resolve.side_effect = reason
            for domain, mx in (("yandex.ru", "10 mx.yandex.ru."), ("gmail.com", "5 gmail-smtp-in.l.google.com.")):
                data = {"Question": [{"name": domain + ".", "type": 15}], "TC": False, "Status": 0}
                for values, expected in (([mx], True), (["0 ."], False), ([], False)):
                    data["Answer"] = [{"type": 15, "data": value} for value in values]
                    response.read.return_value = json.dumps(data).encode()
                    self.assertEqual(accepts_mail(domain), expected)
                data["Status"] = 2
                response.read.return_value = json.dumps(data).encode()
                with self.assertRaises(MailLookupUnavailable):
                    accepts_mail(domain)
        response.status = 503
        with self.assertRaises(MailLookupUnavailable):
            accepts_mail("gmail.com")
