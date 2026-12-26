from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from django.template import Context, Engine


class WhatsAppContactLinksTests(TestCase):
    """Render the actual contact templates with fictitious patient data."""

    def test_whatsapp_links_use_international_phone_normalization(self):
        engine = Engine(
            loaders=[("django.template.loaders.locmem.Loader", {
                "core/base.html": "{% block title %}{% endblock %}{% block content %}{% endblock %}",
            })],
            libraries={"core_extras": "core.templatetags.core_extras"},
        )
        root = Path(__file__).parent / "templates" / "core"
        templates = (
            ("patient_detail.html", "https://web.whatsapp.com/send?phone="),
            ("pacientes_inactivos.html", "https://web.whatsapp.com/send?phone="),
        )
        cases = (
            ("+57 321 555 0123", "573215550123"),
            ("0055 11 95555 0123", "5511955550123"),
            ("099123456", "59899123456"),
            ("+54 9 11 2345 6789", "5491123456789"),
            ("3215550123", None),
            ("", None),
        )
        for filename, url in templates:
            template = engine.from_string((root / filename).read_text(encoding="utf-8"))
            for phone, expected in cases:
                with self.subTest(template=filename, phone=phone):
                    patient = SimpleNamespace(
                        id=1, telefono=phone, nombre="Paciente", apellido="Prueba",
                        appointment_set=SimpleNamespace(all=[]),
                        clinical_records=SimpleNamespace(all=[]),
                    )
                    context = Context({
                        "paciente": patient,
                        "pacientes": [patient],
                        "request": SimpleNamespace(GET={}, get_full_path=lambda: "/prueba/"),
                        "resumen_financiero": {},
                        "titulo": "Prueba",
                        "dias": 30,
                    })
                    # Other links are unrelated to WhatsApp and need no routing or database.
                    with patch("django.urls.reverse", return_value="/prueba/"):
                        html = template.render(context)
                    if expected:
                        self.assertIn(f'href="{url}{expected}"', html)
                        self.assertIn('target="sonrisar_whatsapp"', html)
                    else:
                        self.assertNotIn(f'href="{url}', html)
                        self.assertIn("Revisá el teléfono y su prefijo internacional.", html)
                    self.assertNotIn("598573215550123", html)
                    self.assertNotIn("https://wa.me/", html)
