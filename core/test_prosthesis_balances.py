import json
from unittest.mock import Mock, patch

from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings

from .models import Patient, Prosthesis
from .prosthesis_balances import balances


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "test-balances"}})
class BalanceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.item = Prosthesis.objects.create(paciente=Patient.objects.create(nombre="Test"), monto_total=14500)
        self.req = RequestFactory().get("/", {"ids": self.item.pk})
        self.req.user = Mock(is_authenticated=True)

    @patch("core.prosthesis_balances.requests.get")
    def test_net_and_cache(self, get):
        get.return_value.json.return_value = dict(ok=True, protesis_id=self.item.pk, total_pagado="4500.00")
        for _ in range(2):
            result = json.loads(balances(self.req).content)
            self.assertEqual(result["rows"][str(self.item.pk)]["balance"], "10000.00")
        get.assert_called_once()

    @patch("core.prosthesis_balances.requests.get")
    def test_unknown_is_never_paid(self, get):
        for value in (dict(ok=False), dict(ok=True, protesis_id=-1, total_pagado=14500)):
            get.return_value.json.return_value = value
            self.assertEqual(json.loads(balances(self.req).content)["rows"], {})
        self.assertEqual(get.call_count, 2)
