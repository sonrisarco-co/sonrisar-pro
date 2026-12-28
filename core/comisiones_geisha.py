"""Comisiones del 30%: fondos asignados por tratamiento, sin duplicar cobros."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from types import SimpleNamespace

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum, Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from activity.middleware import manager
from .models import (Appointment, TratamientoGeisha, CobroTratamientoGeisha,
                     LiquidacionGeisha, DetalleLiquidacionGeisha)

CERO = Decimal("0.00")


def responsable(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not manager(request.user):
            raise PermissionDenied("Solo los responsables pueden administrar comisiones.")
        return view(request, *args, **kwargs)
    return wrapped


def fondos(citas, con_detalle=False):
    # No recurrir al booleano pagado ni a valores locales si Cobros no responde.
    from .views import _obtener_pagos_cobros_citas_bulk
    resultado = {}
    ids = sorted(set(citas))
    for inicio in range(0, len(ids), 100):
        lote = ids[inicio:inicio + 100]
        respuesta = _obtener_pagos_cobros_citas_bulk(lote)
        if respuesta is None:
            raise ValidationError("No se pudo verificar Sonrisar Cobros. No se habilitan pagos hasta recuperar la conexión.")
        for pk in lote:
            try:
                valor = Decimal(respuesta[pk]["total_pagado"])
                if not valor.is_finite():
                    raise ValueError
                resultado[pk] = (max(valor, CERO), respuesta[pk]) if con_detalle else max(valor, CERO)
            except (KeyError, InvalidOperation, ValueError, TypeError):
                raise ValidationError("Cobros devolvió información incompleta. Volvé a intentar.")
    return resultado


def lineas_de_cita(cita):
    return list(cita.desglose_tratamientos.select_related("odontologo", "procedimiento").all())


def es_tratamiento_geisha(registro, lineas):
    if lineas:
        return any(d.clave_geisha == registro.clave and d.odontologo.codigo == "geisha" for d in lineas)
    return registro.cita.odontologo.codigo == "geisha"


def fondos_desglosados(linea, cita, lineas, total_neto, resumen, asignaciones_fuente):
    """Solo atribuir el pago a una línea si el total cubre todo el turno,
    o si existe un pago explícito para esa línea. Reservar fondos previos.
    Una devolución sin identificación reduce conservadoramente lo asignable.
    """
    if linea.importe is None:
        return CERO
    hay_importes_pendientes = any(d.importe is None for d in lineas)
    total_cita = sum((d.importe or CERO for d in lineas), CERO)
    if total_cita != (cita.monto_total or CERO):
        return CERO
    propios = {d.clave_geisha: d.importe or CERO for d in lineas if d.odontologo.codigo == "geisha"}
    reservas_ajenas = CERO
    for asignacion in asignaciones_fuente:
        tratamiento = asignacion.tratamiento
        if tratamiento.cita_id != cita.pk or tratamiento.clave not in propios:
            reservas_ajenas += asignacion.monto
        elif asignacion.monto > propios[tratamiento.clave]:
            reservas_ajenas += asignacion.monto - propios[tratamiento.clave]
    try:
        pagos = resumen.get("pagos", [])
        # Compatibilidad con resúmenes históricos sin detalle.
        if not pagos:
            return linea.importe if not hay_importes_pendientes and total_neto >= total_cita + reservas_ajenas else CERO
        bruto = sum((Decimal(p["monto"]) for p in pagos), CERO)
        if not bruto.is_finite() or bruto < total_neto:
            return CERO
        etiquetas = {d.pk: CERO for d in lineas}
        sin_etiqueta = CERO
        por_pago = {}
        for pago in pagos:
            monto = Decimal(pago["monto"])
            if not monto.is_finite() or monto < 0:
                return CERO
            id_linea = pago.get("tratamiento_cita_id")
            # Tag desconocido o de otro paciente: no se considera dinero libre.
            if not id_linea:
                sin_etiqueta += monto
                por_pago[str(pago.get("id"))] = (None, monto)
            elif (str(pago.get("patient_id")) == str(cita.paciente_id)
                  and str(pago.get("appointment_id")) == str(cita.pk)
                  and str(id_linea).isdigit() and int(id_linea) in etiquetas):
                id_linea = int(id_linea)
                etiquetas[id_linea] += monto
                por_pago[str(pago.get("id"))] = (id_linea, monto)
        # Descontar primero devoluciones que se pueden identificar. Las que no
        # se pueden identificar se descuentan conservadoramente de cada bolsa.
        devuelto = bruto - total_neto
        for devolucion in resumen.get("devoluciones", []):
            if not devolucion.get("afecta_saldo_odontologico"):
                continue
            origen = por_pago.get(str(devolucion.get("pago_original_id")))
            monto = Decimal(devolucion["monto"])
            if not origen or monto < 0 or monto > origen[1] or monto > devuelto:
                continue
            id_linea, restante = origen
            por_pago[str(devolucion.get("pago_original_id"))] = (id_linea, restante - monto)
            if id_linea is None:
                sin_etiqueta -= monto
            else:
                etiquetas[id_linea] -= monto
            devuelto -= monto
        sin_etiqueta = max(sin_etiqueta - devuelto, CERO)
        etiquetas = {pk: max(monto - devuelto, CERO) for pk, monto in etiquetas.items()}
        # Nunca reaplicar un importe explícitamente destinado a otra línea,
        # incluso si es un pago superior a su precio.
        faltante_total = sum((max((d.importe or CERO) - etiquetas[d.pk], CERO) for d in lineas), CERO)
        if not hay_importes_pendientes and total_neto >= total_cita + reservas_ajenas and sin_etiqueta >= faltante_total + reservas_ajenas:
            return linea.importe
        claves_linea = {d.clave_geisha: d.pk for d in lineas if d.odontologo.codigo == "geisha"}
        # Los fondos de otras líneas ya liquidadas pueden estar identificados.
        # Solo descontar de lo libre las reservas no cubiertas por esos pagos.
        comprometido = reservas_ajenas
        for a in asignaciones_fuente:
            t = a.tratamiento
            if t.cita_id == cita.pk and t.clave in claves_linea:
                if t.clave != linea.clave_geisha:
                    comprometido += max(min(a.monto, propios[t.clave]) - etiquetas[claves_linea[t.clave]], CERO)
        comprometido = max(comprometido - (CERO if hay_importes_pendientes else sin_etiqueta), CERO)
        return min(linea.importe, max(min(etiquetas[linea.pk], total_neto) - comprometido, CERO))
    except (InvalidOperation, ValueError, TypeError, KeyError):
        return CERO


def evaluar(registros):
    asignaciones = list(CobroTratamientoGeisha.objects.filter(
        tratamiento_id__in=[r.pk for r in registros]).select_related("cita"))
    # One treatment per appointment has an unambiguous price and payment source.
    cantidades = dict(TratamientoGeisha.objects.filter(cita_id__in=[r.cita_id for r in registros])
                     .values("cita_id").annotate(total=Count("pk")).values_list("cita_id", "total"))
    lineas = {}
    for r in registros:
        if r.cita_id not in lineas:
            lineas[r.cita_id] = lineas_de_cita(r.cita)
    detalle = {r.pk: next((d for d in lineas[r.cita_id] if d.clave_geisha == r.clave and d.odontologo.codigo == "geisha"), None) for r in registros}
    con_asignaciones = {a.tratamiento_id for a in asignaciones}
    automaticos = {r.pk for r in registros if (detalle[r.pk] or
                  (not lineas[r.cita_id] and cantidades[r.cita_id] == 1))
                  and r.pk not in con_asignaciones
                  and not DetalleLiquidacionGeisha.objects.filter(tratamiento=r).exists()}
    citas = {a.cita_id for a in asignaciones} | {r.cita_id for r in registros if r.pk in automaticos}
    totales = dict(CobroTratamientoGeisha.objects.filter(cita_id__in=citas)
                   .values("cita_id").annotate(total=Sum("monto")).values_list("cita_id", "total"))
    asignaciones_fuente = {}
    for a in CobroTratamientoGeisha.objects.filter(cita_id__in=citas).select_related("tratamiento"):
        asignaciones_fuente.setdefault(a.cita_id, []).append(a)
    error = ""
    try:
        resumenes = fondos(citas, con_detalle=True)
        disponibles = {pk: par[0] for pk, par in resumenes.items()}
    except ValidationError as exc:
        disponibles = {}
        resumenes = {}
        error = exc.messages[0]
    por_tratamiento = {}
    for asignacion in asignaciones:
        por_tratamiento.setdefault(asignacion.tratamiento_id, []).append(asignacion)
    for registro in registros:
        registro.automatico = registro.pk in automaticos
        registro.desglosado = detalle[registro.pk] is not None
        registro.requiere_desglose = not registro.desglosado and cantidades[registro.cita_id] > 1
        registro.importe_automatico = False
        if registro.desglosado:
            registro.importe = detalle[registro.pk].importe
        elif not lineas[registro.cita_id] and cantidades[registro.cita_id] == 1 and registro.importe is None:
            registro.importe = registro.cita.monto_total or CERO
            registro.importe_automatico = True
        registro.asignaciones = por_tratamiento.get(registro.pk, [])
        if registro.automatico and registro.importe and registro.importe > 0:
            libre = max(disponibles.get(registro.cita_id, CERO) - totales.get(registro.cita_id, CERO), CERO)
            if registro.desglosado:
                monto = fondos_desglosados(detalle[registro.pk], registro.cita, lineas[registro.cita_id],
                    disponibles.get(registro.cita_id, CERO), resumenes.get(registro.cita_id, (CERO, {}))[1],
                    asignaciones_fuente.get(registro.cita_id, []))
            else:
                monto = min(registro.importe, libre)
            if monto:
                registro.asignaciones = [SimpleNamespace(cita_id=registro.cita_id, cita=registro.cita, monto=monto)]
        registro.cobrado = sum((a.monto for a in registro.asignaciones), CERO)
        registro.comision = ((registro.importe or CERO) * Decimal("0.30")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        registro.alerta = "Cobro sin verificar" if registro.automatico and registro.cita_id not in disponibles else ""
        for a in registro.asignaciones:
            if a.cita.paciente_id != registro.cita.paciente_id:
                registro.alerta = "Revisar paciente de la asignación"
            elif a.cita_id not in disponibles:
                registro.alerta = "Cobro sin verificar"
            elif totales.get(a.cita_id, CERO) > disponibles[a.cita_id]:
                registro.alerta = "Revisar cobros: el importe asignado supera lo cobrado actualmente"
        if registro.desglosado and registro.cita_id in resumenes and not registro.automatico:
            propios = [a for a in registro.asignaciones if a.cita_id == registro.cita_id]
            resumen = resumenes[registro.cita_id][1]
            if propios and any(p.get("tratamiento_cita_id") for p in resumen.get("pagos", [])):
                reservas = [a for a in asignaciones_fuente.get(registro.cita_id, [])
                            if a.tratamiento_id != registro.pk]
                cubierto = fondos_desglosados(detalle[registro.pk], registro.cita, lineas[registro.cita_id],
                    disponibles[registro.cita_id], resumen, reservas)
                if cubierto < sum((a.monto for a in propios), CERO):
                    registro.alerta = "Revisar cobros: el importe identificado para el tratamiento ya no cubre la asignación"
        registro.liquidado = DetalleLiquidacionGeisha.objects.filter(tratamiento=registro).exists()
        registro.disponible = bool(not registro.liquidado and not registro.alerta
            and registro.importe and registro.importe > 0 and registro.cobrado == registro.importe
            and registro.estado == "terminado" and registro.cita.estado == "asistio"
            and es_tratamiento_geisha(registro, lineas[registro.cita_id]))
        if registro.liquidado:
            registro.situacion = "Pagada"
        elif registro.alerta:
            registro.situacion = registro.alerta
        elif registro.desglosado and registro.importe == CERO:
            registro.situacion = "Sin costo"
        elif not registro.importe:
            registro.situacion = ("Desglosar importe: varios tratamientos en la cita"
                                  if registro.requiere_desglose else "Definir el total en la cita")
        elif registro.cobrado < registro.importe:
            registro.situacion = "Pendiente de cobro completo"
        elif registro.estado != "terminado":
            registro.situacion = "Pendiente de terminar"
        elif registro.disponible:
            registro.situacion = "Disponible para pagar"
        else:
            registro.situacion = "Revisar atención"
    return error


class ImporteForm(forms.Form):
    importe = forms.DecimalField(label="Importe final del tratamiento", max_digits=10, decimal_places=2, min_value=Decimal("0.01"))


class AsignacionForm(forms.Form):
    cita = forms.ModelChoiceField(queryset=Appointment.objects.none(), label="Cita donde se registró el pago en Cobros")
    monto = forms.DecimalField(label="Importe cobrado asignado (0 para quitar)", max_digits=10, decimal_places=2, min_value=0)

    def __init__(self, *args, paciente_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cita"].queryset = Appointment.objects.filter(paciente_id=paciente_id).order_by("-fecha", "-hora")


class LiquidacionForm(forms.Form):
    fecha = forms.DateField(initial=timezone.localdate, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    metodo = forms.ChoiceField(choices=LiquidacionGeisha._meta.get_field("metodo").choices)
    referencia = forms.CharField(required=False, max_length=200, label="Referencia / observaciones")

    def clean_fecha(self):
        fecha = self.cleaned_data["fecha"]
        if fecha > timezone.localdate():
            raise forms.ValidationError("La fecha de pago no puede ser futura.")
        return fecha


@responsable
def comisiones(request):
    registros = list(TratamientoGeisha.objects.select_related("cita__paciente", "cita__odontologo")
                     .filter(Q(cita__desglose_tratamientos__odontologo__codigo="geisha") |
                             Q(cita__desglose_tratamientos__isnull=True, cita__odontologo__codigo="geisha")).distinct())
    error = evaluar(registros)
    estado = request.GET.get("situacion", "")
    q = request.GET.get("q", "").strip().casefold()
    if q:
        registros = [r for r in registros if q in f"{r.cita.paciente} {r.nombre}".casefold()]
    if estado == "disponibles":
        registros = [r for r in registros if r.disponible]
    elif estado == "pagadas":
        registros = [r for r in registros if r.liquidado]
    elif estado == "pendientes":
        registros = [r for r in registros if not r.liquidado and not r.disponible]
    return render(request, "core/comisiones_geisha.html", {
        "registros": registros, "error_cobros": error, "q": request.GET.get("q", ""),
        "situacion": estado, "form": LiquidacionForm(),
        "total_disponible": sum((r.comision for r in registros if r.disponible), CERO),
        "liquidaciones": LiquidacionGeisha.objects.annotate(total=Sum("detalles__comision")),
    })


@responsable
@transaction.atomic
def detalle(request, id):
    registro = get_object_or_404(TratamientoGeisha.objects.select_for_update().select_related(
        "cita__paciente", "cita__odontologo"), pk=id)
    pagado = DetalleLiquidacionGeisha.objects.filter(tratamiento=registro).exists()
    error = evaluar([registro])
    importe_form = ImporteForm(initial={"importe": registro.importe})
    asignacion_form = AsignacionForm(paciente_id=registro.cita.paciente_id, initial={"cita": registro.cita_id})
    if request.method == "POST":
        if pagado:
            messages.error(request, "La comisión ya fue pagada. Sus importes y asignaciones están bloqueados.")
            return redirect("comision_geisha_detalle", id=id)
        try:
            if request.POST.get("accion") == "importe":
                if registro.desglosado:
                    raise ValidationError("El importe de este tratamiento se modifica desde Montos en Agenda del día.")
                importe_form = ImporteForm(request.POST)
                if importe_form.is_valid():
                    importe = importe_form.cleaned_data["importe"]
                    asignado = registro.cobros_asignados.aggregate(total=Sum("monto"))["total"] or CERO
                    if importe < asignado:
                        raise ValidationError("Quitá primero las asignaciones que superan el nuevo importe.")
                    registro.importe = importe
                    registro.save(update_fields=["importe"])
                    messages.success(request, "Importe actualizado.")
                    return redirect("comision_geisha_detalle", id=id)
            elif request.POST.get("accion") == "asignar":
                asignacion_form = AsignacionForm(request.POST, paciente_id=registro.cita.paciente_id)
                if asignacion_form.is_valid():
                    cita_id = asignacion_form.cleaned_data["cita"].pk
                    cita = Appointment.objects.select_for_update().get(pk=cita_id)
                    monto = asignacion_form.cleaned_data["monto"]
                    if cita.paciente_id != registro.cita.paciente_id:
                        raise ValidationError("El pago debe corresponder al mismo paciente.")
                    otros = CobroTratamientoGeisha.objects.filter(cita=cita).exclude(tratamiento=registro).aggregate(total=Sum("monto"))["total"] or CERO
                    en_tratamiento = registro.cobros_asignados.exclude(cita=cita).aggregate(total=Sum("monto"))["total"] or CERO
                    if monto and (not registro.importe or en_tratamiento + monto > registro.importe):
                        raise ValidationError("Definí el importe final. Lo asignado no puede superar ese importe.")
                    if monto:
                        neto, resumen = fondos([cita.pk], con_detalle=True)[cita.pk]
                        # Un pago identificado para otro procedimiento no puede
                        # convertirse manualmente en comisión de este tratamiento.
                        linea_propia = next((d for d in lineas_de_cita(cita)
                            if cita.pk == registro.cita_id and d.clave_geisha == registro.clave
                            and d.odontologo.codigo == "geisha"), None)
                        try:
                            reservas = sum((Decimal(p["monto"]) for p in resumen.get("pagos", [])
                                if p.get("tratamiento_cita_id") and (not linea_propia or
                                    str(p.get("tratamiento_cita_id")) != str(linea_propia.pk) or
                                    str(p.get("patient_id")) != str(cita.paciente_id) or
                                    str(p.get("appointment_id")) != str(cita.pk))), CERO)
                        except (InvalidOperation, KeyError, TypeError, ValueError):
                            raise ValidationError("No se pudo verificar el destino del pago.")
                        if not reservas.is_finite() or otros + monto > max(neto - reservas, CERO):
                            raise ValidationError("No hay suficiente dinero cobrado disponible en esa cita. Revisá los pagos y las asignaciones a otros tratamientos.")
                    if monto:
                        CobroTratamientoGeisha.objects.update_or_create(tratamiento=registro, cita=cita, defaults={"monto": monto})
                    else:
                        registro.cobros_asignados.filter(cita=cita).delete()
                    messages.success(request, "Asignación actualizada; no se creó un nuevo cobro.")
                    return redirect("comision_geisha_detalle", id=id)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
    return render(request, "core/comision_geisha_detalle.html", {
        "registro": registro, "importe_form": importe_form, "asignacion_form": asignacion_form,
        "error_cobros": error, "pagado": pagado,
    })


@responsable
@require_POST
@transaction.atomic
def liquidar(request):
    form = LiquidacionForm(request.POST)
    try:
        ids = {int(pk) for pk in request.POST.getlist("tratamientos")}
    except (ValueError, TypeError):
        ids = set()
    if not form.is_valid() or not ids:
        messages.error(request, "Seleccioná tratamientos y completá una fecha de pago válida, método y referencia.")
        return redirect("comisiones_geisha")
    registros = list(TratamientoGeisha.objects.select_for_update(of=("self",)).filter(pk__in=ids)
                     .select_related("cita__paciente", "cita__odontologo").order_by("pk"))
    fuentes = set(CobroTratamientoGeisha.objects.filter(tratamiento_id__in=ids).values_list("cita_id", flat=True))
    fuentes.update(r.cita_id for r in registros)
    list(Appointment.objects.select_for_update().filter(pk__in=fuentes).order_by("pk"))
    evaluar(registros)
    if len(registros) != len(ids) or any(not r.disponible for r in registros):
        messages.error(request, "No se registró ningún pago. Todos los tratamientos seleccionados deben estar terminados, cobrados al 100% y sin comisión pagada. Revisá el informe.")
        return redirect("comisiones_geisha")
    liquidacion = LiquidacionGeisha.objects.create(usuario=request.user, **form.cleaned_data)
    for registro in registros:
        # Freeze the price and reserve the verified automatic funds only when paid.
        if registro.importe_automatico:
            registro.save(update_fields=["importe"])
        if registro.automatico:
            CobroTratamientoGeisha.objects.create(tratamiento=registro, cita=registro.cita, monto=registro.importe)
        DetalleLiquidacionGeisha.objects.create(liquidacion=liquidacion, tratamiento=registro,
            paciente=str(registro.cita.paciente), nombre=registro.nombre,
            importe=registro.importe, porcentaje=30, comision=registro.comision)
    messages.success(request, "Pago a Geisha registrado. El comprobante está disponible para imprimir.")
    return redirect("liquidacion_geisha", id=liquidacion.pk)


@responsable
def comprobante(request, id):
    liquidacion = get_object_or_404(LiquidacionGeisha.objects.select_related("usuario"), pk=id)
    return render(request, "core/liquidacion_geisha.html", {"liquidacion": liquidacion,
        "total": liquidacion.detalles.aggregate(total=Sum("comision"))["total"] or CERO})
