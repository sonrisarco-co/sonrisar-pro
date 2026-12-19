from unittest.mock import patch, Mock
from django.test import TestCase, RequestFactory
from .models import Patient, Appointment, Procedure, Prosthesis, Budget
from .agenda_links import candidates, save_new, budget_step, link_return


class AgendaLinksTest(TestCase):
    def setUp(self):
        self.p = Patient.objects.create(nombre="Prueba")
        self.a = Appointment.objects.create(paciente=self.p, fecha="2026-11-21",
            hora="15:30", monto_total=14500, motivo="Prótesis")
        self.a.refresh_from_db()

    def test_copy_once(self):
        self.assertEqual(candidates(self.p.pk).get(), self.a)
        form = Mock()
        form.save.return_value = Prosthesis(paciente=self.p, monto_total=14500)
        post = {"source_visit": self.a.pk, "source_price": "14500.00"}
        self.assertTrue(save_new(form, post))
        self.assertFalse(candidates(self.p.pk).exists())
        self.assertFalse(save_new(form, post))
        self.assertEqual(Appointment.objects.get().monto_total, 14500)

    def test_motives_and_status(self):
        self.a.motivo = "Control"
        self.a.save()
        self.assertFalse(candidates(self.p.pk).exists())
        self.a.procedimientos.add(Procedure.objects.create(nombre="Prótesis"))
        self.assertTrue(candidates(self.p.pk).exists())
        self.a.estado = "cancelado"
        self.a.save()
        self.assertFalse(candidates(self.p.pk).exists())

    @patch("core.agenda_links.manager", return_value=True)
    @patch("core.agenda_links.messages")
    @patch("core.agenda_links.receipts")
    def test_callback(self, receipts, messages, manager):
        b = Budget.objects.create(paciente=self.p, total=10000)
        request = RequestFactory().post("/", {"budget": b.pk})
        request.user = Mock(pk=1)
        request.user.get_username.return_value = "test"
        params = {}
        budget_step(request, self.a, params)
        request.GET = dict(params, pago_id="17", cobro="ok")
        payment = dict(monto="2000", appointment_id=999, concepto="Parcial", fecha="21/11/2026")
        receipts.return_value = {"17": payment}
        link_return(request, self.a)
        self.assertEqual(b.total_pagado, 0)
        payment["appointment_id"] = self.a.pk
        link_return(request, self.a)
        link_return(request, self.a)
        self.assertEqual(b.total_pagado, 2000)
