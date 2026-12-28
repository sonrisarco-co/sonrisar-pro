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
        self.assertTrue(form.is_valid(), form.errors)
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

    def datos_montos(self, cita, importes):
        datos = {}
        for linea in cita.desglose_tratamientos.all():
            datos[f"original_{linea.pk}"] = "" if linea.importe is None else str(linea.importe)
            nuevo = importes.get(linea.procedimiento_id, linea.importe)
            datos[f"importe_{linea.pk}"] = "" if nuevo is None else str(nuevo)
        return datos

    def crear_sin_importes(self, estado="pendiente"):
        datos = {**self.datos, "estado": estado, "monto_total": "",
                 f"importe_{self.limpieza.pk}": "", f"importe_{self.ajuste.pk}": ""}
        form = AppointmentForm(datos)
        self.assertTrue(form.is_valid(), form.errors)
        return form.save()

    def test_agendar_sin_importes_y_definir_al_final_desde_agenda(self):
        from .views import _armar_cita_agenda_rapida, _obtener_contexto_financiero_citas
        cita = self.crear_sin_importes()
        self.assertIsNone(cita.monto_total)
        self.assertEqual(cita.desglose_tratamientos.filter(importe__isnull=True).count(), 2)
        self.assertEqual(cita.duracion, 15)
        form = AppointmentForm(instance=cita)
        self.assertIsNone(form[f"importe_{self.limpieza.pk}"].value())
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 0)):
            contexto = _obtener_contexto_financiero_citas([cita], cita.fecha)
        self.assertEqual(contexto[cita.pk]["deuda_cita"], 0)
        dto = _armar_cita_agenda_rapida(cita, contexto)
        self.assertTrue(dto["importes_pendientes"])
        self.assertEqual(dto["monto_total"], 0)
        self.assertEqual(dto["monto_agrupable"], 0)
        linea = cita.desglose_tratamientos.get(odontologo=self.geisha)
        for parametros in ({"tratamiento": linea.pk}, {}):
            respuesta = self.client.get(reverse("cobros_nuevo_desde_cita", args=[cita.pk]), parametros)
            self.assertNotIn("appointment_id=", respuesta.url)
        cita.estado = "asistio"
        cita.save(update_fields=["estado"])
        registro = cita.tratamientos_geisha.get()
        self.assertIsNone(registro.importe)
        registro.estado = "terminado"
        registro.save()
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 0)):
            evaluar([registro])
            self.assertFalse(registro.disponible)
            url = reverse("appointment_update_amount", args=[cita.pk])
            datos = self.datos_montos(cita, {self.ajuste.pk: "1300.00", self.limpieza.pk: "1000.00"})
            respuesta = self.client.post(url, datos)
            self.assertEqual(respuesta.status_code, 200, respuesta.content)
            # La solicitud repetida desde una pestaña vieja debe fallar sin sobrescribir.
            respuesta = self.client.post(url, datos)
            self.assertEqual(respuesta.status_code, 409, respuesta.content)
        cita.refresh_from_db(); registro.refresh_from_db()
        self.assertEqual(cita.monto_total, Decimal("2300"))
        self.assertEqual(cita.duracion, 15)
        self.assertEqual(cita.estado, "asistio")
        self.assertEqual(registro.importe, Decimal("1000"))
        self.assertEqual(registro.estado, "terminado")
        self.assertEqual(cita.desglose_tratamientos.get(odontologo=self.rodrigo).importe, Decimal("1300"))
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 0)):
            contexto = _obtener_contexto_financiero_citas([cita], cita.fecha)
        self.assertEqual(contexto[cita.pk]["deuda_cita"], Decimal("2300"))
        self.assertFalse(_armar_cita_agenda_rapida(cita, contexto)["importes_pendientes"])
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 2300)):
            evaluar([registro])
            self.assertTrue(registro.disponible)
            self.assertEqual(registro.comision, Decimal("300"))

    def test_diferenciar_cero_de_importe_pendiente_y_agenda(self):
        from django.template.loader import render_to_string
        from .views import _armar_cita_agenda_rapida
        cita = self.crear_sin_importes()
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 0)):
            url = reverse("appointment_update_amount", args=[cita.pk])
            respuesta = self.client.post(url, self.datos_montos(cita, {self.ajuste.pk: "0"}))
            self.assertEqual(respuesta.status_code, 200, respuesta.content)
        cita.refresh_from_db()
        self.assertEqual(cita.monto_total, Decimal("0"))
        self.assertEqual(cita.desglose_tratamientos.get(odontologo=self.rodrigo).importe, Decimal("0"))
        self.assertIsNone(cita.desglose_tratamientos.get(odontologo=self.geisha).importe)
        dto = _armar_cita_agenda_rapida(cita, {})
        self.assertTrue(dto["importes_pendientes"])
        html = render_to_string("core/_appointment_motives.html", {"cita": dto})
        self.assertIn("Sin costo", html)
        self.assertIn("Importe por definir", html)
        with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 0)):
            respuesta = self.client.post(url, self.datos_montos(cita, {self.limpieza.pk: "0"}))
            self.assertEqual(respuesta.status_code, 200)
        cita.refresh_from_db()
        dto = _armar_cita_agenda_rapida(cita, {})
        self.assertFalse(dto["importes_pendientes"])
        self.assertTrue(dto["sin_costo_confirmado"])

    def test_importe_pendiente_no_genera_comision_por_pago_global(self):
        form = AppointmentForm({**self.datos, "estado": "asistio", f"importe_{self.ajuste.pk}": ""})
        self.assertTrue(form.is_valid(), form.errors)
        cita = form.save()
        registro = cita.tratamientos_geisha.get()
        registro.estado = "terminado"; registro.save()
        linea = cita.desglose_tratamientos.get(odontologo=self.geisha)
        for pagos, esperado in [([], False), ([self.pago(cita, None, 1000)], False),
                                 ([self.pago(cita, linea, 1000)], True)]:
            with patch("core.views._obtener_pagos_cobros_citas_bulk", return_value=self.resumen(cita, 1000, pagos)):
                evaluar([registro])
                self.assertEqual(registro.disponible, esperado)

    def test_montos_rapidos_protegen_cobros_e_importes_invalidos(self):
        cita = self.crear()
        url = reverse("appointment_update_amount", args=[cita.pk])
        linea = cita.desglose_tratamientos.get(odontologo=self.geisha)
        for valor in ("-1", "NaN", "1.999", "100000000"):
            respuesta = self.client.post(url, self.datos_montos(cita, {self.limpieza.pk: valor}))
            self.assertEqual(respuesta.status_code, 400)
        with patch("core.views._obtener_pagos_cobros_citas_bulk",
                   return_value=self.resumen(cita, 1000, [self.pago(cita, linea, 1000)])):
            respuesta = self.client.post(url, self.datos_montos(cita, {self.limpieza.pk: "1500"}))
            self.assertEqual(respuesta.status_code, 409)
            # Corrección de otro tratamiento antes de cobrarlo sí es posible.
            respuesta = self.client.post(url, self.datos_montos(cita, {self.ajuste.pk: "1300"}))
            self.assertEqual(respuesta.status_code, 200, respuesta.content)
        cita.refresh_from_db()
        self.assertEqual(cita.monto_total, Decimal("2300"))
        self.assertEqual(cita.desglose_tratamientos.get(pk=linea.pk).importe, Decimal("1000"))

    def test_formulario_normal_sin_importe(self):
        self.assertIsNone(AppointmentForm()["monto_total"].value())
        datos = {**self.datos, "monto_total": "", "procedimientos": [self.ajuste.pk]}
        datos.pop("desglosar_tratamientos")
        form = AppointmentForm(datos)
        self.assertTrue(form.is_valid(), form.errors)
        cita = form.save()
        self.assertIsNone(cita.monto_total)
        respuesta = self.client.post(reverse("appointment_update_amount", args=[cita.pk]), {"monto_total": "1300,00"})
        self.assertEqual(respuesta.status_code, 200)
        cita.refresh_from_db()
        self.assertEqual(cita.monto_total, Decimal("1300"))

    def test_agenda_renderiza_boton_montos_y_no_cobro_global_pendiente(self):
        cita = self.crear_sin_importes()
        with patch("core.views._obtener_contexto_financiero_citas", return_value={}), \
             patch("core.views.obtener_resumen_cobros_pacientes_bulk", return_value={}):
            respuesta = self.client.get(reverse("agenda_day", args=[20, 10, 2026]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, f'id="cita-{cita.pk}"')
        self.assertContains(respuesta, "Definir montos")
        self.assertContains(respuesta, 'data-linea-monto="', count=2)
        self.assertContains(respuesta, 'data-importe=""', count=2)
        self.assertNotContains(respuesta, 'class="btn btn-sm btn-outline-primary js-cobrar-cita-agenda"')
        self.assertContains(respuesta, 'id="agendaMontosForm"')
        self.assertNotContains(respuesta, 'class="badge badge-sin-deuda"')
