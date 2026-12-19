from unittest.mock import Mock, patch
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from .models import Patient, Prosthesis
from .lab_payments import mark_lab, select_deliveries, summary, today
from datetime import timedelta


class LabPaymentTests(TestCase):
    def setUp(self):
        p = Patient.objects.create(nombre="Prueba")
        self.item = Prosthesis.objects.create(paciente=p, estado="entregada", monto_total=14500)

    def submit(self, action="pagar", version=0, allowed=True, **data):
        req = RequestFactory().post("/", {"accion": action, "version": version, "fecha_pago": today().isoformat(), **data})
        req.user = Mock(is_authenticated=True)
        req.user.get_username.return_value = "responsable"
        with patch("core.lab_payments.manager", return_value=allowed), patch(
                "core.lab_payments.messages"), patch("core.lab_payments.reverse", return_value="/protesis/"):
            return mark_lab(req, self.item.pk)

    def test_mark_once_and_undo(self):
        self.assertTrue(select_deliveries([self.item], "lab_sin_marcar"))
        self.submit()
        self.submit()
        first = self.item.marcas_laboratorio.get()
        self.assertEqual(first.usuario, "responsable")
        self.assertTrue(select_deliveries([self.item], "lab_pagadas"))
        self.submit("deshacer", first.pk)
        self.assertEqual(self.item.marcas_laboratorio.count(), 2)
        self.assertTrue(select_deliveries([self.item], "lab_sin_marcar"))
        self.item.refresh_from_db()
        self.assertEqual(self.item.estado, "entregada")
        self.assertEqual(self.item.monto_total, 14500)

    def test_only_manager_and_delivered(self):
        with self.assertRaises(PermissionDenied):
            self.submit(allowed=False)
        self.item.estado = "laboratorio"
        self.item.save()
        self.submit()
        self.assertFalse(self.item.marcas_laboratorio.exists())
        self.assertFalse(select_deliveries([self.item], "lab_sin_marcar"))

    def test_dates_and_pending(self):
        for bad in ("", "invalida", (today()+timedelta(days=1)).isoformat()):
            self.submit(fecha_pago=bad)
        self.assertFalse(self.item.marcas_laboratorio.exists())
        self.submit("pendiente", costo="4000", laboratorio="Lab")
        last = self.item.marcas_laboratorio.get()
        self.assertIsNone(last.fecha_pago)
        rows = select_deliveries([self.item], "lab_pendientes")
        self.assertEqual(summary(rows, "2025-05")[1]["total"], 4000)
        self.submit("pagar", last.pk, fecha_pago="2025-05-10", costo="4000", laboratorio="Lab")
        rows = select_deliveries([self.item], "lab_pagadas")
        self.assertEqual(summary(rows, "2025-05")[0]["total"], 4000)
        self.assertEqual(rows[0].margen_lab, 10500)
        self.assertFalse(summary(rows, "2025-06")[0]["rows"])
        self.assertFalse(summary(rows, "2025-05")[1]["rows"])

    def test_legacy_date_correction(self):
        old = self.item.marcas_laboratorio.create(pagada=True, usuario="test")
        self.assertEqual(len(summary(select_deliveries([self.item], "todas"), "2025-05")[2]["rows"]), 1)
        self.submit("editar", old.pk, fecha_pago="2025-05-01")
        self.assertEqual(self.item.marcas_laboratorio.count(), 2)
        self.assertEqual(summary(select_deliveries([self.item], "todas"), "2025-05")[0]["missing"], 1)
