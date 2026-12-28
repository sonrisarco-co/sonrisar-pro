from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, RequestFactory
from django.urls import reverse

from .comisiones_geisha import evaluar
from .forms import AppointmentForm
from .models import Appointment, AppointmentTreatment, Patient, Procedure, Odontologo, DetalleLiquidacionGeisha
from .views import agenda_day, agenda_pro
from .views_tratamientos import atenciones_geisha


class CitasCompartidasTests(TestCase):
    def setUp(self):
        self.rodrigo = Odontologo.objects.get(codigo="rodrigo")
        self.geisha = Odontologo.objects.get(codigo="geisha")
        self.paciente = Patient.objects.create(nombre="Paciente", apellido="Ejemplo")
        self.user = User.objects.create_superuser("resp", password="prueba")
        self.client.force_login(self.user)
        self.assertEqual(AppointmentForm()["odontologo"].value(), self.rodrigo.pk)
        self.limpieza = Procedure.objects.get(nombre="Limpieza")
        self.ajuste = Procedure.objects.get(nombre="Ajuste (ortodoncia)")
        self.datos = {"paciente": self.paciente.pk, "fecha": "2026-10-20",
            "hora": "10:00", "duracion": 15, "odontologo": self.rodrigo.pk,
            "estado": "pendiente", "procedimientos": [self.limpieza.pk, self.ajuste.pk],
            "desglosar_tratamientos": "on",
            f"profesional_{self.limpieza.pk}": self.geisha.pk,
            f"importe_{self.limpieza.pk}": "1000.00",
            f"profesional_{self.ajuste.pk}": self.rodrigo.pk,
            f"importe_{self.ajuste.pk}": "1000.00",
            "monto_total": "123.00"}

    def crear(self, estado="asistio"):
        form = AppointmentForm({**self.datos, "estado": estado})
        self.assertTrue(form.is_valid(), form.errors)
        return form.save()

    def resumen(self, cita, total, pagos=None, devoluciones=None):
        return {cita.pk: {"total_pagado": str(total), "pagos": pagos or [],
                          "devoluciones": devoluciones or []}}

    def pago(self, cita, linea, monto, id=1):
        return {"id": id, "appointment_id": cita.pk, "patient_id": cita.paciente_id,
                "tratamiento_cita_id": linea.pk if linea else None, "monto": str(monto)}

    def test_turno_15_min_y_comision_unicamente_geisha(self):
        cita = self.crear()
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(cita.duracion, 15)
        self.assertEqual(cita.odontologo, self.rodrigo)
        self.assertEqual(cita.monto_total, Decimal("2000"))
        self.assertEqual(cita.profesionales_nombres, "Rodrigo · Geisha")
        self.assertEqual(cita.desglose_tratamientos.count(), 2)
        registro = atenciones_geisha().get()
        self.assertEqual(registro.nombre, "Limpieza")
        self.assertEqual(registro.importe, Decimal("1000"))
        registro.estado = "terminado"; registro.save()
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 2000)):
            evaluar([registro])
            self.assertTrue(registro.disponible)
            self.assertEqual(registro.comision, Decimal("300.00"))
            respuesta = self.client.post(reverse("comisiones_geisha_liquidar"), {
                "tratamientos": [registro.pk], "fecha": date.today().isoformat(), "metodo": "efectivo"})
            self.assertEqual(respuesta.status_code, 302)
            self.assertEqual(DetalleLiquidacionGeisha.objects.get().comision, Decimal("300"))
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 2000)):
            form = AppointmentForm({**self.datos, f"profesional_{self.limpieza.pk}": self.rodrigo.pk}, instance=cita)
            self.assertFalse(form.is_valid())
        self.assertEqual(self.client.post(reverse("appointment_update_amount", args=[cita.pk]), {"monto_total": 100}).status_code, 400)

    def test_pago_parcial_no_identificado_y_pago_rodrigo_no_comision(self):
        cita = self.crear()
        registro = cita.tratamientos_geisha.get()
        registro.estado = "terminado"; registro.save()
        rodrigo = cita.desglose_tratamientos.get(odontologo=self.rodrigo)
        geisha = cita.desglose_tratamientos.get(odontologo=self.geisha)
        for total, pagos, disponible in [
            (1000, [], False),
            (1000, [self.pago(cita, rodrigo, 1000)], False),
            (2000, [self.pago(cita, rodrigo, 2000)], False),
            (600, [self.pago(cita, geisha, 600)], False),
            (1000, [self.pago(cita, geisha, 1000)], True),
            (2000, [self.pago(cita, None, 2000)], True),
        ]:
            with self.subTest(total=total, pagos=pagos), patch("core.views._obtener_pagos_cobros_citas_bulk",
                return_value=self.resumen(cita, total, pagos)):
                evaluar([registro])
                self.assertEqual(registro.disponible, disponible)
        # Devolución del pago de Geisha impide la comisión.
        pagos = [self.pago(cita, geisha, 1000), self.pago(cita, rodrigo, 1000, 2)]
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 1900, pagos, [
            {"pago_original_id": 1, "monto": "100", "afecta_saldo_odontologico": True}])):
            evaluar([registro])
            self.assertFalse(registro.disponible)

    def test_edicion_y_filtros_agenda(self):
        cita = self.crear("pendiente")
        self.assertFalse(cita.tratamientos_geisha.exists())
        form = AppointmentForm(instance=cita)
        self.assertTrue(form["desglosar_tratamientos"].value())
        self.assertEqual(form[f"profesional_{self.limpieza.pk}"].value(), self.geisha.pk)
        for profesional in (self.geisha, self.rodrigo):
            with patch("core.views.render", side_effect=lambda r, t, c: c), \
                 patch("core.views._obtener_contexto_financiero_citas", return_value={}), \
                 patch("core.views.obtener_resumen_cobros_pacientes_bulk", return_value={}):
                diario = agenda_day(RequestFactory().get("/", {"odontologo": profesional.pk}), 20, 10, 2026)
                citas = [c for h in diario["horarios"] for c in h["citas_exactas"]]
                self.assertEqual([c["id"] for c in citas], [cita.pk])
                calendario = agenda_pro(RequestFactory().get("/", {"fecha": "2026-10-20", "odontologo": profesional.pk}))
                ids = [c["id"] for f in calendario["filas"] for celda in f["celdas"] for c in celda["citas"]]
                self.assertEqual(ids, [cita.pk])

    def test_validacion_importe_y_cobro_individual(self):
        form = AppointmentForm({**self.datos, f"importe_{self.limpieza.pk}": ""})
        self.assertFalse(form.is_valid())
        cita = self.crear()
        linea = cita.desglose_tratamientos.get(odontologo=self.geisha)
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 0)):
            respuesta = self.client.get(reverse("cobros_nuevo_desde_cita", args=[cita.pk]), {"tratamiento": linea.pk})
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn(f"tratamiento_cita_id={linea.pk}", respuesta.url)
        self.assertIn(f"appointment_id={cita.pk}", respuesta.url)
        self.assertIn("monto=1000.00", respuesta.url)
        with patch("core.views._obtener_pagos_cobros_citas_bulk",
                   return_value=self.resumen(cita, 1000, [self.pago(cita, linea, 1000)])):
            respuesta = self.client.get(reverse("cobros_nuevo_desde_cita", args=[cita.pk]), {"tratamiento": linea.pk})
            self.assertNotIn("tratamiento_cita_id=", respuesta.url)

    def test_no_asignar_manualmente_cobro_explicito_de_rodrigo(self):
        cita = self.crear()
        registro = cita.tratamientos_geisha.get()
        registro.estado = "terminado"; registro.save()
        rodrigo = cita.desglose_tratamientos.get(odontologo=self.rodrigo)
        with patch("core.views._obtener_pagos_cobros_citas_bulk",
                   return_value=self.resumen(cita, 1000, [self.pago(cita, rodrigo, 1000)])):
            self.client.post(reverse("comision_geisha_detalle", args=[registro.pk]), {
                "accion": "asignar", "cita": cita.pk, "monto": "1000"})
            self.assertFalse(registro.cobros_asignados.exists())

    def test_no_eliminar_linea_con_pago_individual(self):
        cita = self.crear()
        linea = cita.desglose_tratamientos.get(odontologo=self.geisha)
        with patch("core.views._obtener_pagos_cobros_citas_bulk",
                   return_value=self.resumen(cita, 1000, [self.pago(cita, linea, 1000)])):
            form = AppointmentForm({**self.datos, f"profesional_{self.limpieza.pk}": self.rodrigo.pk}, instance=cita)
            self.assertFalse(form.is_valid())
        linea.refresh_from_db()
        self.assertEqual(linea.odontologo, self.geisha)

    def test_varios_tratamientos_mismo_profesional_y_colores(self):
        from django.template.loader import render_to_string

        tpi = Procedure.objects.get(nombre="T.P.I")
        datos = {**self.datos, "estado": "asistio",
                 "procedimientos": [self.ajuste.pk, self.limpieza.pk, tpi.pk],
                 f"profesional_{tpi.pk}": self.geisha.pk,
                 f"importe_{tpi.pk}": "2000.00"}
        form = AppointmentForm(datos)
        self.assertTrue(form.is_valid(), form.errors)
        cita = form.save()
        self.assertEqual(cita.monto_total, Decimal("4000.00"))
        self.assertEqual(cita.duracion, 15)
        self.assertEqual(cita.desglose_tratamientos.filter(odontologo=self.geisha).count(), 2)
        self.assertEqual(set(cita.tratamientos_geisha.values_list("nombre", flat=True)), {"Limpieza", "T.P.I"})

        normal = render_to_string("core/_appointment_motives.html", {"cita": {
            "procedimientos": ["Ajuste (ortodoncia)", "Limpieza", "T.P.I"]}})
        compartida = render_to_string("core/_appointment_motives.html", {"cita": {
            "desglose": cita.desglose_tratamientos.all()}})
        historica = render_to_string("core/_appointment_motives.html", {"cita": {"motivo": "T.P.I"}})
        for texto, color in (("Ajuste (ortodoncia)", "#26ABA5"), ("Limpieza", "#0dcaf0"), ("T.P.I", "#435b18")):
            badge = f'<span class="badge" style="background:{color};">{texto}</span>'
            self.assertIn(badge, normal)
            self.assertIn(badge, compartida)
        self.assertIn('<span class="badge" style="background:#435b18;">T.P.I</span>', historica)
