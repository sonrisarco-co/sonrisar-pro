from django.test import TestCase
from django.http import QueryDict
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from .models import Patient, Appointment, Budget, BudgetItem, Prosthesis, Replacement
from .reconciliation import apply_choice


class ReplacementTest(TestCase):
    def test_partial_receipts_and_replacement(self):
        p = Patient.objects.create(nombre="Prueba")
        b = Budget.objects.create(paciente=p, total=10000)
        for value in (4000, 1500, 4500):
            item = BudgetItem.objects.create(presupuesto=b, valor=value, total_item=value)
        a, d = [Appointment.objects.create(paciente=p, fecha=date, hora="15:30", monto_total=value)
                for date, value in [("2026-07-14", 10000), ("2026-11-21", 14500)]]
        prosthesis = Prosthesis.objects.create(paciente=p)
        payments = {str(i): dict(monto="2000", concepto="Parcial", fecha="01/01/2026")
                    for i in range(1, 6)}
        link = QueryDict(f"action=link&budget={b.pk}&payment=1&payment=2&payment=3&payment=4&payment=5")
        apply_choice(p, link, payments, "test")
        self.assertEqual(b.saldo_pendiente, 0)
        with self.assertRaises(ValidationError):
            apply_choice(p, link, payments, "test")
        post = dict(action="replace", item=item.pk, source=a.pk, target=d.pk,
                    reason="Cambio", prosthesis=prosthesis.pk)
        apply_choice(p, post, payments, "test")
        with self.assertRaises((ValidationError, IntegrityError)):
            apply_choice(p, post, payments, "test")
        prosthesis.refresh_from_db()
        self.assertEqual(prosthesis.monto_total, 10000)
        self.assertEqual(Replacement.objects.get().bruto, 14500)
        self.assertEqual(sum(x.monto_total for x in Appointment.objects.all()) - b.total_pagado, 10000)
