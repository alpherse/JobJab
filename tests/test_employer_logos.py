import json
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from app.employer_logos import SOURCE_LOGOS, employer_logo

APP = Path(__file__).resolve().parents[1] / "app"


class EmployerLogoTests(unittest.TestCase):
    def test_domain_takes_priority(self):
        self.assertEqual(employer_logo("www.yandex.ru", "МТС"), "yandex.svg")
        self.assertIsNone(employer_logo("other.example", "Яндекс"))

    def test_exact_name_only(self):
        self.assertEqual(employer_logo(None, 'ПАО «МТС»'), "employers/mts.png")
        self.assertEqual(employer_logo(None, 'ООО "ЯНДЕКС"'), "yandex.svg")
        self.assertIsNone(employer_logo(None, "Партнёр Яндекса"))
        self.assertIsNone(employer_logo(None, None))

    def test_assets_and_aliases(self):
        for item in json.loads((APP / "employer_logos.json").read_text(encoding="utf-8")):
            self.assertTrue((APP / "static" / item["file"]).is_file())
            for name in item["names"]:
                self.assertEqual(employer_logo(None, name), item["file"])
            for domain in item["domains"]:
                self.assertEqual(employer_logo(domain, None), item["file"])

    def test_source_assets(self):
        for item in SOURCE_LOGOS.values():
            self.assertTrue((APP / "static" / item["file"]).is_file())
            self.assertTrue(item["name"])

    def test_logo_priority(self):
        template = Environment(loader=FileSystemLoader(APP / "templates")).get_template("employer_icon.html")

        def render(name, code="trudvsem"):
            return template.render(
                vacancy=dict(employer_domain=None, employer_name=name, source_code=code),
                employer_logo=employer_logo, source_logos=SOURCE_LOGOS, url_for=lambda _, path: path,
            )

        self.assertIn('src="/yandex.svg"', render("Яндекс"))
        self.assertNotIn("trudvsem.png", render("Яндекс"))
        self.assertIn('src="/sources/trudvsem.png"', render("Орбита"))
        self.assertIn('title="Источник вакансии — Работа России"', render(None))
        self.assertNotIn("<img", render("Орбита", "other"))
