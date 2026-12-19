from unittest.mock import Mock, patch
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from .models import Patient, Prosthesis
from .lab_payments import mark_lab, select_deliveries


class LabPaymentTests(TestCase):
    def setUp(self):
        p = Patient.objects.create(nombre="Prueba")
        self.item = Prosthesis.objects.create(paciente=p, estado="entregada", monto_total=14500)

    def submit(self, action="pagar", version=0, allowed=True):
        req = RequestFactory().post("/", {"accion": action, "version": version})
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
