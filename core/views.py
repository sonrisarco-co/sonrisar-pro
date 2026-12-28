from django.shortcuts import render, redirect, get_object_or_404
from .whatsapp_phone import normalizar_telefono_whatsapp
from .scheduling import en_descanso, fecha_uruguay, minutos, se_cruzan, reservar_grilla, validar_reserva, bloquear_agenda_fecha
from datetime import date, time, timedelta, datetime
import requests
from django.utils.text import slugify

import calendar
#from core.models import Cita
from django.db.models import Q, F, Max, Min, Sum, OuterRef, Subquery
from django.db import transaction
from django.core.exceptions import ValidationError
from django.contrib import messages

from django.conf import settings
from urllib.parse import urlencode, quote, urlsplit, parse_qsl

from django.http import JsonResponse
from django.urls import reverse
from django.contrib.auth.decorators import login_required

from django.utils.http import urlencode, url_has_allowed_host_and_scheme

from django.contrib import messages

from django.core.paginator import Paginator
from django.core.cache import cache

from django.http import HttpResponse
from django.template.loader import get_template
import pdfkit

from django.utils.timezone import localdate, now
from django.utils import timezone
from django.utils.timezone import localtime

from calendar import monthrange

from django.views.decorators.http import require_POST

from decimal import Decimal, InvalidOperation

import json
from urllib.request import urlopen
from urllib.error import URLError, HTTPError




from .models import (
    Patient,
    Appointment,
    Procedure,
    ClinicalRecord,
    Budget,
    BudgetItem,
    Payment,
    Prosthesis,
    OrdenLaboratorio,
    Inventory,
    InventoryMovement,
    ClinicalRecord,
    RayosX,
    BudgetPayment,
    BudgetAdjustment,
    BudgetCreditTransfer,
    OdontogramTooth,
    OdontogramaCara,
    DayBlock,
    TimeBlock,
    AgendaReminder,
    ClinicalAlert,
)

from .forms import (
    PatientForm,
    AppointmentForm,
    ClinicalRecordForm,
    BudgetForm,
    InventoryForm,
    InventoryMovementForm,
    ProsthesisForm,
    OrdenLaboratorioForm,
    RayosXForm,
    BudgetPaymentForm,
)


# =============================
# 🌟 PANEL PRINCIPAL
# =============================
from django.db.models import Count

def home(request):
    today = fecha_uruguay()

    primera_cita_paciente = (
        Appointment.objects
        .filter(paciente_id=OuterRef("paciente_id"))
        .order_by("fecha", "hora", "id")
        .values("id")[:1]
    )

    citas_hoy = list(
        Appointment.objects
        .filter(fecha=today)
        .annotate(primera_cita_id=Subquery(primera_cita_paciente))
        .select_related("paciente")
        .prefetch_related("procedimientos")
        .order_by("hora", "id")
    )

    pacientes_primera_vez_hoy = sum(
        1 for cita in citas_hoy if cita.id == cita.primera_cita_id
    )
    citas_hoy_pendientes = sum(cita.estado == "pendiente" for cita in citas_hoy)
    citas_hoy_confirmadas = sum(cita.estado == "confirmado" for cita in citas_hoy)
    citas_hoy_atendidas = sum(cita.estado == "asistio" for cita in citas_hoy)

    contextos_financieros_hoy = _obtener_contexto_financiero_citas(
        citas_hoy,
        today,
    ) if citas_hoy else {}

    total_cobrado_hoy = sum(
        (
            _decimal_seguro(contextos_financieros_hoy.get(cita.id, {}).get("pago_cita", 0))
            for cita in citas_hoy
        ),
        Decimal("0"),
    )
    deuda_por_paciente = {}
    for cita in citas_hoy:
        deuda_por_paciente[cita.paciente_id] = _decimal_seguro(
            contextos_financieros_hoy.get(cita.id, {}).get("deuda_cita", 0)
        )
    deuda_pendiente_hoy = sum(
        (max(deuda, Decimal("0")) for deuda in deuda_por_paciente.values()),
        Decimal("0"),
    )

    citas_futuras = (
        Appointment.objects
        .filter(fecha__gt=today)
        .exclude(estado="cancelado")
    )
    proxima_fecha = citas_futuras.order_by("fecha").values_list("fecha", flat=True).first()
    proximas_citas = list(
        citas_futuras
        .filter(fecha=proxima_fecha)
        .select_related("paciente")
        .prefetch_related("procedimientos")
        .order_by("hora", "id")
    )

    alertas_clinicas = list(
        ClinicalAlert.objects
        .filter(realizado=False)
        .select_related("paciente")
        .order_by("fecha_revision", "-creado")[:6]
    )
    alertas_administrativas = list(
        AgendaReminder.objects
        .filter(realizado=False)
        .select_related("paciente")
        .order_by("fecha", "-id")[:6]
    )

    month = int(request.GET.get("month", today.month))
    year = int(request.GET.get("year", today.year))

    citas = Appointment.objects.filter(
        fecha__year=year,
        fecha__month=month
    )

    total = citas.count()
    asistieron = citas.filter(estado="asistio").count()
    no_asistieron = citas.filter(estado="no_asistio").count()
    confirmados = citas.filter(estado="confirmado").count()
    cancelados = citas.filter(estado="cancelado").count()
    pendientes = citas.filter(estado="pendiente").count()

    porcentaje = 0
    if total > 0:
        porcentaje = round((asistieron / total) * 100, 1)

    ausentismo_real = 0
    total_con_resultado = asistieron + no_asistieron

    if total_con_resultado > 0:
        ausentismo_real = round(
            (no_asistieron / total_con_resultado) * 100,
            1
        )

    ranking = (
        citas.filter(estado="no_asistio")
        .values("paciente__apellido", "paciente__nombre")
        .annotate(faltas=Count("id"))
        .order_by("-faltas")
    )

    prev_month = month - 1 if month > 1 else 12
    prev_year = year - 1 if month == 1 else year

    next_month = month + 1 if month < 12 else 1
    next_year = year + 1 if month == 12 else year

    context = {
        "today": today,
        "citas_hoy": citas_hoy,
        "total_citas_hoy": len(citas_hoy),
        "pacientes_primera_vez_hoy": pacientes_primera_vez_hoy,
        "citas_hoy_pendientes": citas_hoy_pendientes,
        "citas_hoy_confirmadas": citas_hoy_confirmadas,
        "citas_hoy_atendidas": citas_hoy_atendidas,
        "total_cobrado_hoy": total_cobrado_hoy,
        "deuda_pendiente_hoy": deuda_pendiente_hoy,
        "proximas_citas": proximas_citas,
        "proxima_fecha": proxima_fecha,
        "alertas_clinicas": alertas_clinicas,
        "alertas_administrativas": alertas_administrativas,
        "total": total,
        "asistieron": asistieron,
        "no_asistieron": no_asistieron,
        "confirmados": confirmados,
        "cancelados": cancelados,
        "pendientes": pendientes,
        "porcentaje": porcentaje,
        "ausentismo_real": ausentismo_real,
        "month": month,
        "year": year,
        "ranking": ranking,
        "prev_month": prev_month,
        "prev_year": prev_year,
        "next_month": next_month,
        "next_year": next_year,
    }

    return render(request, "core/home.html", context)




# =========================
# PACIENTES (COMPLETO)
# =========================


def patient_list(request):
    from activity.live import patients_revision
    live_revision = patients_revision()

    # 🔍 Buscar por nombre, apellido, CI o teléfono
    query = " ".join(request.GET.get("q", "").replace(",", " ").split())
    pacientes_queryset = Patient.objects.order_by("nombre", "pk")
    page_number = request.GET.get("page")
    if query:
        pacientes_queryset = pacientes_queryset.order_by("apellido", "nombre", "pk")
        for term in query.split():
            pacientes_queryset = pacientes_queryset.filter(
                Q(nombre__icontains=term) | Q(apellido__icontains=term)
                | Q(ci__icontains=term) | Q(telefono__icontains=term)
            )

    paginator = Paginator(pacientes_queryset, 20)
    locate = request.GET.get("locate", "")
    if not query and locate.isascii() and locate.isdigit() and len(locate) <= 18:
        target = pacientes_queryset.filter(pk=int(locate)).first()
        if target:
            before = pacientes_queryset.filter(
                Q(nombre__lt=target.nombre) | Q(nombre=target.nombre, pk__lt=target.pk)
            ).count()
            number = before // paginator.per_page + 1
            return redirect(f"{reverse('patient_list')}?page={number}#patient-{target.pk}")
    pacientes = paginator.get_page(page_number)

    # 🕒 Contador de pacientes inactivos
    fecha_limite = timezone.now().date() - timedelta(days=90)

    cantidad_inactivos = Patient.objects.annotate(
        ultima_cita=Max("appointment__fecha")
    ).filter(
        ultima_cita__isnull=False,
        ultima_cita__lt=fecha_limite
    ).count()

    return render(
        request,
        "core/patients_list.html",
        {
            "patients_live_revision": live_revision,
            "pacientes": pacientes,
            "query": query,
            "cantidad_inactivos": cantidad_inactivos,
        }
    )



def _obtener_resumen_financiero_ficha(paciente):
    """
    Resumen financiero liviano para la Ficha del paciente.

    Usa exactamente la misma fuente rápida por patient_id que Agenda del día
    y Pacientes deudores, evitando inconsistencias entre pantallas.

    Rendimiento:
    - Una sola consulta HTTP a Sonrisar Cobros.
    - No consulta cita por cita.
    - No hace búsquedas repetidas por nombre.
    """
    resumen_cobros = obtener_resumen_cobros_paciente(paciente)

    disponible = bool(resumen_cobros.get("ok"))
    total_pagado = _decimal_seguro(
        resumen_cobros.get("total_pagado", 0)
    )

    total_cobrable = obtener_total_cobrable_paciente_desde_pro(paciente)
    deuda = total_cobrable - total_pagado

    if deuda < 0:
        deuda = Decimal("0")

    return {
        "disponible": disponible,
        "error": resumen_cobros.get("error"),
        "deuda": deuda,
        "sin_deuda": deuda <= 0,
        "total_pagado": total_pagado,

        # El endpoint rápido devuelve el total consolidado, no el detalle
        # del último movimiento. Dejamos estos campos vacíos para que el
        # template muestre el total pagado registrado sin inventar datos.
        "ultimo_pago": None,
        "recibo_url": "",
    }


def _patients_return_url(value):
    """Accept only the local patient list, retaining search and pagination."""
    try:
        target = urlsplit(value or "")
    except ValueError:
        return ""
    if target.scheme or target.netloc or target.path != reverse("patient_list"):
        return ""
    return target.path + ("?" + target.query if target.query else "")


def patient_detail(request, id):
    from django.urls import resolve, Resolver404
    from django.utils.http import url_has_allowed_host_and_scheme

    return_url = request.GET.get("next", "")
    return_label = "Volver"
    if not url_has_allowed_host_and_scheme(return_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return_url = ""
    if return_url:
        try:
            origin_view = resolve(urlsplit(return_url).path).url_name
            if origin_view == "agenda_day":
                return_label = "Volver a la agenda"
            elif origin_view == "agenda_pro":
                return_label = "Volver al calendario"
        except (Resolver404, ValueError):
            pass
    paciente = get_object_or_404(Patient, id=id)

    hoy = timezone.localdate()
    hora_actual = timezone.localtime().time()
    edad = calcular_edad(paciente.fecha_nacimiento)

    citas_paciente = (
        Appointment.objects
        .filter(paciente=paciente)
        .exclude(estado="cancelado")
        .prefetch_related("procedimientos")
    )

    ultima_cita = (
        citas_paciente
        .filter(
            Q(fecha__lt=hoy) |
            Q(fecha=hoy, hora__lte=hora_actual)
        )
        .order_by("-fecha", "-hora")
        .first()
    )

    proxima_cita = (
        citas_paciente
        .filter(
            Q(fecha__gt=hoy) |
            Q(fecha=hoy, hora__gt=hora_actual)
        )
        .order_by("fecha", "hora")
        .first()
    )

    resumen_financiero = _obtener_resumen_financiero_ficha(paciente)

    return render(
        request,
        "core/patient_detail.html",
        {
            "paciente": paciente,
            "edad": edad,
            "ultima_cita": ultima_cita,
            "proxima_cita": proxima_cita,
            "resumen_financiero": resumen_financiero,
            "patients_return_url": _patients_return_url(request.GET.get("next")) or reverse("patient_list"),
            "detail_return_url": return_url,
            "detail_return_label": return_label,
        },
    )


def patient_appointments(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)

    citas = Appointment.objects.filter(
        paciente=paciente
    ).select_related("odontologo").order_by("fecha", "hora")

    return render(request, "core/patient_appointments.html", {
        "paciente": paciente,
        "citas": citas,
    })



def _ci_sin_formato(valor):
    # No descartar letras de documentos extranjeros ni truncar documentos largos.
    if any(c not in "0123456789.- \t\r\n" for c in valor):
        return valor.strip()
    return "".join(c for c in valor.strip() if c not in ".- \t\r\n")


def _ci_duplicada(ci, paciente_id=None):
    from django.db.models import Value
    from django.db.models.functions import Replace

    expresion = "ci"
    for separador in (".", "-", " ", "\t", "\r", "\n"):
        expresion = Replace(expresion, Value(separador), Value(""))
    pacientes = Patient.objects.annotate(ci_comparable=expresion).filter(
        ci_comparable=_ci_sin_formato(ci)
    )
    if not _ci_sin_formato(ci).isascii() or not _ci_sin_formato(ci).isdigit():
        pacientes = Patient.objects.filter(ci=ci.strip())
    if paciente_id is not None:
        pacientes = pacientes.exclude(pk=paciente_id)
    return pacientes.exists()


def patient_new(request):

    next_url = request.GET.get("next") or request.POST.get("next") or ""

    if request.method == "POST":
        ci = _ci_sin_formato(request.POST.get("ci", ""))
        telefono = request.POST.get("telefono", "").strip()

        error = ""
        if not ci or not telefono:
            error = "La cédula y el teléfono son obligatorios."
        elif _ci_duplicada(ci):
            error = "Ya existe un paciente con esa C.I. Revisá su ficha antes de crear otro."
        if error:
            messages.error(request, error)
            return render(request, "core/patient_new.html", {
                "next": next_url,
                "form_data": request.POST,
            })

        paciente = Patient.objects.create(
            nombre=request.POST.get("nombre", "").strip(),
            apellido=request.POST.get("apellido", "").strip(),
            ci=ci,
            fecha_nacimiento=request.POST.get("fecha_nacimiento") or None,
            telefono=telefono,
            email=request.POST.get("email", "").strip(),
            direccion=request.POST.get("direccion", "").strip(),
        )

        # 🔁 volver a donde estaba (agenda)
        if next_url:
            sep = "&" if "?" in next_url else "?"
            return redirect(f"{next_url}{sep}paciente_id={paciente.id}")

        return redirect("patient_list")

    return render(request, "core/patient_new.html", {
        "next": next_url
    })

from django.views.decorators.http import require_http_methods
from django.template.loader import render_to_string

@require_http_methods(["GET", "POST"])
def patient_quick_new(request):
    """
    Crear paciente desde un modal (AJAX).
    GET  -> devuelve HTML del formulario
    POST -> crea paciente y devuelve JSON con id + texto
    """
    if request.method == "POST":
        ci = _ci_sin_formato(request.POST.get("ci", ""))
        telefono = request.POST.get("telefono", "").strip()

        error = ""
        if not ci or not telefono:
            error = "La cédula y el teléfono son obligatorios."
        elif _ci_duplicada(ci):
            error = "Ya existe un paciente con esa C.I. Revisá su ficha antes de crear otro."
        if error:
            return JsonResponse({"success": False, "error": error}, status=400)

        paciente = Patient.objects.create(
            nombre=request.POST.get("nombre", "").strip(),
            apellido=request.POST.get("apellido", "").strip(),
            ci=ci,
            fecha_nacimiento=request.POST.get("fecha_nacimiento") or None,
            telefono=telefono,
            email=request.POST.get("email", "").strip(),
            direccion=request.POST.get("direccion", "").strip(),
        )

        return JsonResponse({
            "success": True,
            "id": paciente.id,
            "text": f"{paciente.apellido}, {paciente.nombre}"
        })

    # GET: devolvemos el formulario HTML para el modal
    html = render_to_string("core/patient_quick_form.html", {}, request=request)
    return JsonResponse({"success": True, "html": html})



def patient_edit(request, id):
    paciente = get_object_or_404(Patient, id=id)

    next_url = request.GET.get("next") or request.POST.get("next")

    if request.method == "POST":
        ci = _ci_sin_formato(request.POST.get("ci", ""))
        telefono = request.POST.get("telefono", "").strip()

        error = ""
        if not ci or not telefono:
            error = "La cédula y el teléfono son obligatorios."
        elif ci != _ci_sin_formato(paciente.ci) and _ci_duplicada(ci, paciente.id):
            error = "Ya existe otro paciente con esa C.I."
        if error:
            messages.error(request, error)
            return render(request, "core/patient_edit.html", {
                "paciente": paciente,
                "next": next_url,
                "form_data": request.POST,
            })

        paciente.nombre = request.POST.get("nombre", "").strip()
        paciente.apellido = request.POST.get("apellido", "").strip()
        # Conservar el valor histórico cuando solo cambió su presentación.
        if ci != _ci_sin_formato(paciente.ci):
            paciente.ci = ci
        paciente.fecha_nacimiento = request.POST.get("fecha_nacimiento") or None
        paciente.telefono = telefono
        paciente.email = request.POST.get("email", "").strip()
        paciente.direccion = request.POST.get("direccion", "").strip()
        paciente.save()

        if next_url:
            return redirect(
                f"{reverse('patient_detail', args=[paciente.id])}?next={quote(next_url)}"
            )

        return redirect("patient_detail", id=paciente.id)

    return render(
        request,
        "core/patient_edit.html",
        {
            "paciente": paciente,
            "next": next_url,
        }
    )



def patient_delete(request, id):
    paciente = get_object_or_404(Patient, id=id)

    if request.method == "POST":
        paciente.delete()
        return redirect("patient_list")

    return render(request, "core/patient_delete.html", {"paciente": paciente})



# =============================
# 📅 CITAS / AGENDA
# =============================
def citas_list(request):
    citas = Appointment.objects.all().order_by("fecha", "hora")
    return render(request, "core/citas.html", {"citas": citas})


from django.urls import reverse


def _calendar_saved_appointment_url(next_url, cita):
    """Return to the saved appointment, including when its date/time changed."""
    target = urlsplit(next_url)
    if target.scheme or target.netloc or target.path != reverse("agenda_pro"):
        return next_url
    if target.fragment == "agenda-origen":
        return next_url
    params = dict(parse_qsl(target.query, keep_blank_values=True))
    params["fecha"] = cita.fecha.isoformat()
    params["mini_fecha"] = cita.fecha.isoformat()
    if params.get("odontologo"):
        if not cita.incluye_odontologo(params["odontologo"]):
            ids = [d.odontologo_id for d in cita.desglose_tratamientos.all()]
            params["odontologo"] = str(ids[0] if ids else cita.odontologo_id)
    # A previous patient search may hide the saved appointment.
    params.pop("q", None)
    return f"{target.path}?{urlencode(params)}#cita-{cita.pk}"


@transaction.atomic
def appointment_new(request):
    fecha = request.GET.get("fecha")
    hora = request.GET.get("hora")
    paciente_id = request.GET.get("paciente_id")

    next_url = request.GET.get("next") or request.POST.get("next")

    if not next_url:
        next_url = reverse("agenda_calendar")

    initial_data = {}

    if fecha:
        initial_data["fecha"] = fecha

    if hora:
        initial_data["hora"] = hora

    if paciente_id:
        initial_data["paciente"] = paciente_id

    # 🚫 VALIDAR HORARIOS BLOQUEADOS (14:00 a 15:00 solo de lunes a viernes)
    fecha_obj = None
    if fecha:
        try:
            fecha_obj = datetime.strptime(fecha, "%Y-%m-%d").date()
        except Exception:
            fecha_obj = None

    if fecha_obj and hora and hora.startswith("14:") and fecha_obj.weekday() < 5:
        messages.error(request, "Ese horario está bloqueado.")
        return redirect(next_url)

    # 🚫 VALIDAR DÍA BLOQUEADO
    if fecha_obj:
        try:
            if DayBlock.objects.filter(fecha=fecha_obj).exists():
                messages.error(request, "Ese día está bloqueado.")
                return redirect(next_url)

            # 🚫 VALIDAR HORARIO BLOQUEADO MANUALMENTE
            if hora:
                try:
                    hora_obj = datetime.strptime(hora, "%H:%M").time()
                    if TimeBlock.objects.filter(fecha=fecha_obj, hora=hora_obj).exists():
                        messages.error(request, "Ese horario está bloqueado.")
                        return redirect(next_url)
                except ValueError:
                    pass

        except Exception:
            pass

    if request.method == "POST":
        form = AppointmentForm(request.POST)

        if form.is_valid():

            nueva_cita = form.save(commit=False)

            # 🚫 VALIDAR HORARIO EN POST
            hora_cita = nueva_cita.hora.strftime("%H:%M")

            if en_descanso(nueva_cita.fecha, nueva_cita.hora, nueva_cita.duracion):
                messages.error(request, "Ese horario está bloqueado.")
                return redirect(next_url)

            # 🚫 VALIDAR DÍA BLOQUEADO
            if DayBlock.objects.filter(fecha=nueva_cita.fecha).exists():
                messages.error(request, "Ese día está bloqueado.")
                return redirect(next_url)

            # 🚫 VALIDAR HORARIO BLOQUEADO MANUALMENTE
            if TimeBlock.objects.filter(
                fecha=nueva_cita.fecha,
                hora=nueva_cita.hora
            ).exists():
                messages.error(request, "Ese horario está bloqueado.")
                return redirect(next_url)

            # Avisar antes de crear otra cita del paciente en el mismo mes.
            from django.core import signing

            citas_mes = list(
                Appointment.objects.filter(
                    paciente_id=nueva_cita.paciente_id,
                    fecha__year=nueva_cita.fecha.year,
                    fecha__month=nueva_cita.fecha.month,
                ).exclude(estado="cancelado").order_by("fecha", "hora", "id")
            )
            if citas_mes:
                referencia = (
                    str(nueva_cita.paciente_id) + ":" +
                    nueva_cita.fecha.isoformat() + ":" +
                    ",".join(str(c.pk) for c in citas_mes)
                )
                confirmado = False
                try:
                    confirmado = (
                        signing.Signer(salt="citas-mismo-mes").unsign(
                            request.POST.get("confirmacion_citas_mes", "")
                        ) == referencia
                    )
                except signing.BadSignature:
                    pass

                if not confirmado:
                    datos = [
                        (nombre, valor)
                        for nombre, valores in request.POST.lists()
                        if nombre not in {
                            "csrfmiddlewaretoken", "confirmacion_citas_mes"
                        }
                        for valor in valores
                    ]
                    return render(
                        request,
                        "core/appointment_month_confirm.html",
                        {
                            "paciente": nueva_cita.paciente,
                            "fecha": nueva_cita.fecha,
                            "citas_mes": citas_mes,
                            "datos": datos,
                            "confirmacion_citas_mes": signing.Signer(
                                salt="citas-mismo-mes"
                            ).sign(referencia),
                            "next": next_url,
                        },
                    )

            nueva_cita.save()
            form.save_m2m()

            return redirect(_calendar_saved_appointment_url(next_url, nueva_cita))

    else:
        form = AppointmentForm(initial=initial_data)

    return render(
        request,
        "core/appointment_form.html",
        {
            "form": form,
            "next": next_url,
            "titulo": "Nueva cita",
        }
    )


@transaction.atomic
def appointment_edit(request, id):
    cita = get_object_or_404(Appointment.objects.select_for_update(), id=id)

    next_url = request.GET.get("next") or request.POST.get("next")
    if not next_url:
        next_url = reverse("agenda_pro")

    # Al editar desde el calendario, vuelve a la misma fila horaria.
    volver_hora = request.GET.get("volver_hora")
    if volver_hora and "#hora-" not in next_url:
        try:
            hora_ancla = datetime.strptime(volver_hora, "%H:%M").strftime("%H%M")
            next_url = f"{next_url}#hora-{hora_ancla}"
        except ValueError:
            pass

    es_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    if request.method == "POST":
        form = AppointmentForm(request.POST, instance=cita)

        if form.is_valid():
            cita = form.save()
            next_url = _calendar_saved_appointment_url(next_url, cita)

            if es_ajax:
                return JsonResponse({
                    "success": True,
                    "redirect_url": next_url
                })

            return redirect(next_url)

    else:
        form = AppointmentForm(instance=cita)

    template_name = "core/appointment_form_partial.html" if es_ajax else "core/appointment_form.html"

    return render(
        request,
        template_name,
        {
            "form": form,
            "titulo": "Editar Cita",
            "next": next_url,
        }
    )


@require_POST
def appointment_confirm(request, id):
    cita = get_object_or_404(Appointment, id=id)
    nuevo_estado = request.POST.get("estado", "confirmado")
    if nuevo_estado not in {"confirmado", "sin_respuesta"}:
        return JsonResponse({"success": False, "error": "Estado no válido."}, status=400)
    permitidos = {"pendiente", "En espera", "sin_respuesta"}
    if nuevo_estado == "sin_respuesta":
        permitidos.add("confirmado")
    if cita.estado not in permitidos:
        return JsonResponse({
            "success": False,
            "error": "Esta cita ya no está pendiente de confirmación.",
        }, status=409)
    with transaction.atomic():
        cita = Appointment.objects.select_for_update().get(pk=cita.pk)
        if cita.estado not in permitidos:
            return JsonResponse({"success": False, "error": "El estado de la cita cambió. Actualizá la agenda."}, status=409)
        cita.estado = nuevo_estado
        try:
            validar_reserva(cita)
        except ValidationError as error:
            return JsonResponse({"success": False, "error": " ".join(error.messages)}, status=409)
        cita.save(update_fields=["estado"])
    return JsonResponse({"success": True, "estado": cita.get_estado_display()})


@require_POST
def appointment_cancel(request, id):
    cita = get_object_or_404(Appointment, id=id)
    cita.estado = "cancelado"
    cita.save(update_fields=["estado"])
    return JsonResponse({"success": True, "estado": cita.get_estado_display()})


@require_POST
def appointment_attended(request, id):
    with transaction.atomic():
        cita = get_object_or_404(Appointment.objects.select_for_update(), id=id)
        if cita.estado == "cancelado":
            return JsonResponse({"success": False, "error": "La cita está cancelada."}, status=409)
        cobertura = {}
        if request.POST.get("usar_saldo") == "1":
            # La cobertura ya se calcula desde cargos y crédito. Confirmar
            # asistencia no debe crear otro pago ni descontar crédito otra vez.
            Patient.objects.select_for_update().get(pk=cita.paciente_id)
            contexto = _obtener_contexto_financiero_citas([cita], cita.fecha).get(cita.id, {})
            saldo = _decimal_seguro(contexto.get("saldo_usado", 0))
            if not contexto or contexto.get("cobros_error") or saldo <= 0:
                return JsonResponse({"success": False, "error": "No se pudo confirmar saldo para esta cita. Actualizá la agenda y revisá el saldo disponible."}, status=409)
            cobertura = {"saldo_usado": str(saldo), "pendiente": str(contexto.get("deuda_cita", 0))}
        cita.estado = "asistio"
        cita.save(update_fields=["estado"])
    return JsonResponse({"success": True, "estado": cita.get_estado_display(), **cobertura})


@require_POST
def appointment_no_show(request, id):
    cita = get_object_or_404(Appointment, id=id)
    if cita.estado == "cancelado":
        return JsonResponse({"success": False, "error": "La cita está cancelada."}, status=409)
    cita.estado = "no_asistio"
    cita.save(update_fields=["estado"])
    return JsonResponse({"success": True, "estado": cita.get_estado_display()})


@require_POST
@transaction.atomic
def appointment_update_amount(request, id):
    cita = get_object_or_404(Appointment.objects.select_for_update(), id=id)
    lineas = list(cita.desglose_tratamientos.select_related("odontologo", "procedimiento"))
    if lineas:
        if not any(k.startswith("importe_") for k in request.POST):
            return JsonResponse({"success": False, "error": "Usá Montos para actualizar los importes de cada tratamiento."}, status=400)
        from .appointment_amounts import actualizar_importes_desglosados
        return actualizar_importes_desglosados(cita, lineas, request.POST)
    monto_texto = (request.POST.get("monto_total") or "").strip()
    monto_texto = monto_texto.replace("$", "").replace(" ", "")

    if "," in monto_texto and "." in monto_texto:
        if monto_texto.rfind(",") > monto_texto.rfind("."):
            monto_texto = monto_texto.replace(".", "").replace(",", ".")
        else:
            monto_texto = monto_texto.replace(",", "")
    else:
        monto_texto = monto_texto.replace(",", ".")

    try:
        monto = Decimal(monto_texto).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return JsonResponse({
            "success": False,
            "error": "Ingresá un monto válido.",
        }, status=400)

    if not monto.is_finite() or monto < 0 or monto > Decimal("99999999.99"):
        return JsonResponse({
            "success": False,
            "error": "El monto debe estar entre $0 y $99.999.999,99.",
        }, status=400)

    cita.monto_total = monto
    cita.save(update_fields=["monto_total"])

    return JsonResponse({
        "success": True,
        "monto_total": str(monto),
    })


def appointment_delete(request, id):
    cita = get_object_or_404(Appointment, id=id)
    next_url = request.GET.get("next") or request.POST.get("next") or ""
    fecha = cita.fecha

    if request.method == "POST":
        cita.delete()

        if next_url:
            return redirect(next_url)

        return redirect(
            "agenda_day",
            day=fecha.day,
            month=fecha.month,
            year=fecha.year
        )

    return render(request, "core/appointment_confirm_delete.html", {
        "cita": cita,
        "next": next_url,
    })



@require_POST
@transaction.atomic
def appointment_move_time(request, id):

    cita = get_object_or_404(Appointment, id=id)

    hora_str = request.POST.get("hora", "").strip()
    fecha_str = request.POST.get("fecha", "").strip()

    if not hora_str:
        return JsonResponse({
            "success": False,
            "error": "Hora no recibida."
        }, status=400)

    if not fecha_str:
        return JsonResponse({
            "success": False,
            "error": "Fecha no recibida."
        }, status=400)

    try:
        nueva_hora = datetime.strptime(hora_str, "%H:%M").time()
    except ValueError:
        return JsonResponse({
            "success": False,
            "error": "Formato de hora inválido."
        }, status=400)

    try:
        nueva_fecha = datetime.strptime(
            fecha_str,
            "%Y-%m-%d"
        ).date()
    except ValueError:
        return JsonResponse({
            "success": False,
            "error": "Formato de fecha inválido."
        }, status=400)

    # 🚫 BLOQUEO DESCANSO (sábado queda libre)
    if en_descanso(nueva_fecha, nueva_hora, cita.duracion):
        return JsonResponse({
            "success": False,
            "error": "Ese horario está bloqueado."
        }, status=400)

    # 🚫 DÍA BLOQUEADO
    if DayBlock.objects.filter(fecha=nueva_fecha).exists():
        return JsonResponse({
            "success": False,
            "error": "Ese día está bloqueado."
        }, status=400)

    # 🚫 HORARIO BLOQUEADO MANUALMENTE
    if TimeBlock.objects.filter(fecha=nueva_fecha, hora=nueva_hora).exists():
        return JsonResponse({
            "success": False,
            "error": "Ese horario está bloqueado."
        }, status=400)

    cita.hora = nueva_hora
    cita.fecha = nueva_fecha
    try:
        validar_reserva(cita)
    except ValidationError as error:
        return JsonResponse({"success": False, "error": " ".join(error.messages)}, status=400)

    cita.save(update_fields=["hora", "fecha"])

    return JsonResponse({"success": True})

# =========================
# 📋 LISTA DE HISTORIAS
# =========================

import json

def clinical_records_list(request, patient_id):
    search_return_url = ""
    try:
        target = urlsplit(request.GET.get("next", ""))
        if not target.scheme and not target.netloc and target.path == reverse("clinical_record_search"):
            search_return_url = target.path + ("?" + target.query if target.query else "")
    except ValueError:
        pass
    paciente = get_object_or_404(Patient, id=patient_id)

    registros = ClinicalRecord.objects.filter(
        paciente_id=patient_id
    ).order_by("-fecha", "-id")

    pagos_cobros, pagos_error = obtener_pagos_cobros_paciente(request, paciente)

    return render(
        request,
        "core/clinical_records_list.html",
        {
            "paciente": paciente,
            "registros": registros,
            "search_return_url": search_return_url,
            "pagos_cobros": pagos_cobros,
            "pagos_error": pagos_error,
        }
    )


def calcular_edad(fecha_nacimiento):
    if not fecha_nacimiento:
        return None

    hoy = date.today()
    edad = hoy.year - fecha_nacimiento.year

    if (hoy.month, hoy.day) < (fecha_nacimiento.month, fecha_nacimiento.day):
        edad -= 1

    return edad


def obtener_marcas_odontograma(paciente):
    """
    Odontograma simplificado Opción A:
    una sola marca por pieza dental.

    Devuelve un diccionario así:
    {
        "18": "caries",
        "17": "obturado"
    }

    Se siguen usando los campos existentes de OdontogramTooth:
    - numero = pieza dental
    - estado = tratamiento
    - pos_x / pos_y quedan en 0 para compatibilidad con registros viejos
    """
    return {
        str(d.numero): d.estado
        for d in OdontogramTooth.objects.filter(paciente=paciente).exclude(estado="sano")
        if str(d.numero).strip() and str(d.numero) != "marca"
    }


def guardar_odontograma_desde_post(request, paciente):
    data = request.POST.get("odontograma_data", "")

    if not data:
        return

    try:
        marcas = json.loads(data)
    except Exception:
        return

    estados_validos = {
        "caries",
        "obturado",
        "corona",
        "endodoncia",
        "implante",
        "extraccion",
        "ausente",
        "sano",
    }

    # Nuevo formato recomendado: {"18": "caries", "17": "obturado"}
    if isinstance(marcas, dict):
        OdontogramTooth.objects.filter(paciente=paciente).delete()

        for pieza, estado in marcas.items():
            pieza = str(pieza).strip()
            estado = str(estado).strip()

            if not pieza or estado not in estados_validos or estado == "sano":
                continue

            OdontogramTooth.objects.create(
                paciente=paciente,
                numero=pieza,
                estado=estado,
                pos_x=0,
                pos_y=0,
            )
        return

    # Compatibilidad con el odontograma viejo por coordenadas.
    if isinstance(marcas, list):
        OdontogramTooth.objects.filter(paciente=paciente).delete()

        for marca in marcas:
            estado = marca.get("estado")
            pieza = marca.get("pieza") or marca.get("numero") or "marca"
            x = marca.get("x", 0)
            y = marca.get("y", 0)

            if not estado or estado not in estados_validos:
                continue

            OdontogramTooth.objects.create(
                paciente=paciente,
                numero=str(pieza),
                estado=estado,
                pos_x=float(x or 0),
                pos_y=float(y or 0),
            )


def odontograma_paciente(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)

    if request.method == "POST":
        guardar_odontograma_desde_post(request, paciente)
        messages.success(request, "Odontograma guardado correctamente.")
        return redirect("odontograma_paciente", patient_id=paciente.id)

    return render(
        request,
        "core/odontograma_paciente.html",
        {
            "paciente": paciente,
            "odontograma_marcas": json.dumps(obtener_marcas_odontograma(paciente)),
            "avisos_clinicos": ClinicalAlert.objects.filter(
                paciente=paciente,
                realizado=False
            ).order_by("fecha_revision", "-creado"),
        }
    )


def odontograma_profesional(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)

    if request.method == "POST":
        # Guardado normal desde el formulario del odontograma nuevo.
        if request.POST.get("odontograma_data"):
            guardar_odontograma_desde_post(request, paciente)
            messages.success(request, "Odontograma guardado correctamente.")

            next_url = request.GET.get("next") or request.POST.get("next")

            if next_url:
                return redirect(next_url)

            return redirect(
                "odontograma_profesional",
                patient_id=paciente.id
            )

        # Guardado AJAX opcional: pieza + estado.
        pieza = request.POST.get("pieza")
        estado = request.POST.get("estado")

        estados_validos = {
            "caries",
            "obturado",
            "corona",
            "endodoncia",
            "implante",
            "extraccion",
            "ausente",
            "sano",
        }

        if pieza and estado in estados_validos:
            if estado == "sano":
                OdontogramTooth.objects.filter(paciente=paciente, numero=pieza).delete()
            else:
                OdontogramTooth.objects.update_or_create(
                    paciente=paciente,
                    numero=pieza,
                    defaults={
                        "estado": estado,
                        "pos_x": 0,
                        "pos_y": 0,
                    }
                )
            return JsonResponse({"success": True})

        return JsonResponse({"success": False}, status=400)

    marcas = obtener_marcas_odontograma(paciente)

    return render(
        request,
        "core/odontograma_profesional.html",
        {
            "paciente": paciente,
            "marcas": json.dumps(marcas),
        }
    )


@require_POST
def clinical_alert_create(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)
    titulo = request.POST.get("titulo", "").strip()
    detalle = request.POST.get("detalle", "").strip()
    mes_revision = request.POST.get("mes_revision", "").strip()
    fecha_revision = None

    if mes_revision:
        try:
            # Se guarda el primer día del mes para mantener el DateField actual
            # sin necesidad de migraciones. En pantalla se muestra solo mes/año.
            fecha_revision = datetime.strptime(mes_revision, "%Y-%m").date()
        except ValueError:
            messages.error(request, "El mes de revisión no es válido.")
            next_url = request.POST.get("next") or reverse("clinical_records_list", args=[paciente.id])
            return redirect(next_url)

    next_url = request.POST.get("next") or reverse("clinical_records_list", args=[paciente.id])

    if not titulo:
        messages.error(request, "Escribí un título para el aviso clínico.")
        return redirect(next_url)

    ClinicalAlert.objects.create(
        paciente=paciente,
        titulo=titulo,
        detalle=detalle,
        fecha_revision=fecha_revision,
    )
    messages.success(request, "Aviso clínico agregado.")
    return redirect(next_url)


@require_POST
def clinical_alert_done(request, alert_id):
    aviso = get_object_or_404(ClinicalAlert, id=alert_id)
    next_url = request.POST.get("next") or reverse("clinical_records_list", args=[aviso.paciente_id])
    aviso.realizado = True
    aviso.save(update_fields=["realizado", "actualizado"])
    messages.success(request, "Aviso clínico marcado como realizado.")
    return redirect(next_url)


@require_POST
def clinical_alert_delete(request, alert_id):
    aviso = get_object_or_404(ClinicalAlert, id=alert_id)
    paciente_id = aviso.paciente_id
    next_url = request.POST.get("next") or reverse("clinical_records_list", args=[paciente_id])
    aviso.delete()
    messages.success(request, "Aviso clínico eliminado.")
    return redirect(next_url)


def clinical_record_new(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)

    volver_url = request.GET.get("next") or request.POST.get("next")

    cita_id = request.GET.get("appointment_id") or request.POST.get("appointment_id")
    cita = None
    fecha_seleccionada = None

    fecha_param = request.GET.get("fecha")
    if fecha_param:
        try:
            fecha_candidata = date.fromisoformat(fecha_param)
            if fecha_candidata <= timezone.localdate():
                fecha_seleccionada = fecha_candidata
        except ValueError:
            pass

    if cita_id:
        cita = Appointment.objects.filter(
            id=cita_id,
            paciente=paciente
        ).prefetch_related("procedimientos").first()

    if not cita and request.method == "GET" and fecha_seleccionada:
        cita = (
            Appointment.objects
            .filter(paciente=paciente, fecha=fecha_seleccionada)
            .exclude(estado="cancelado")
            .prefetch_related("procedimientos")
            .order_by("hora", "id")
            .first()
        )

    if request.method == "POST":
        form = ClinicalRecordForm(request.POST)

        if form.is_valid():
            registro = form.save(commit=False)
            registro.paciente = paciente
            registro.save()

            guardar_odontograma_desde_post(request, paciente)

            # Si la Historia Clínica se abrió desde una cita de Agenda,
            # marcamos únicamente que la HC fue actualizada.
            # NO modificamos el estado de asistencia.
            if cita and not cita.historia_actualizada:
                cita.historia_actualizada = True
                cita.save(update_fields=["historia_actualizada"])

            if volver_url:
                return redirect(volver_url)

            return redirect("clinical_record_detail", registro_id=registro.id)

    else:
        fecha_registro = cita.fecha if cita else (fecha_seleccionada or timezone.localdate())
        form = ClinicalRecordForm(initial={"fecha": fecha_registro})

        if cita:
            tratamientos = list(dict.fromkeys(
                p.nombre for p in cita.procedimientos.all()
            ))
            if not tratamientos and cita.motivo:
                tratamientos = [cita.motivo]
            tratamientos_txt = ", ".join(tratamientos)

            form.initial["motivo"] = cita.motivo

            fecha_hoy = fecha_registro.strftime("%d/%m/%Y")

            texto_evolucion = (
                f"{fecha_hoy} – Tratamiento: {tratamientos_txt}.\n"
                "Arco sup:\n"
                "Arco inf:\n"
                "Próxima cita:"
            )

            form.initial["evolucion"] = texto_evolucion

    if not volver_url:
        volver_url = reverse("clinical_records_list", args=[paciente.id])

    return render(
        request,
        "core/clinical_record_form.html",
        {
            "form": form,
            "paciente": paciente,
            "fecha_hoy": timezone.localdate().strftime("%d/%m/%Y"),
            "fecha_hoy_date": timezone.localdate(),
            "volver_url": volver_url,
            "appointment_id": cita.id if cita else "",
            "odontograma_marcas": json.dumps(obtener_marcas_odontograma(paciente)),
            "avisos_clinicos": ClinicalAlert.objects.filter(
                paciente=paciente,
                realizado=False
            ).order_by("fecha_revision", "-creado"),
        },
    )


def clinical_record_detail(request, registro_id):
    registro = get_object_or_404(ClinicalRecord, id=registro_id)
    paciente = registro.paciente

    historias = ClinicalRecord.objects.filter(
        paciente=paciente
    ).order_by("-fecha", "-id")

    rayos = paciente.rayos_x.all().order_by("-fecha")

    pagos_cobros, pagos_error = obtener_pagos_cobros_paciente(request, paciente)

    edad = calcular_edad(paciente.fecha_nacimiento)

    return render(
        request,
        "core/clinical_record_detail.html",
        {
            "registro": registro,
            "paciente": paciente,
            "edad": edad,
            "historias": historias,
            "rayos": rayos,
            "pagos_cobros": pagos_cobros,
            "pagos_error": pagos_error,
            "odontograma_marcas": json.dumps(obtener_marcas_odontograma(paciente)),
        }
    )


def clinical_record_edit(request, registro_id):
    registro = get_object_or_404(ClinicalRecord, id=registro_id)
    paciente = registro.paciente
    evolucion_anterior = (registro.evolucion or "").strip()

    # Debe definirse antes del bloque POST porque se usa al guardar.
    volver_url = request.GET.get("next") or request.POST.get("next")

    cita_id = request.GET.get("appointment_id") or request.POST.get("appointment_id")
    cita = None

    if cita_id:
        cita = Appointment.objects.filter(
            id=cita_id,
            paciente=paciente
        ).prefetch_related("procedimientos").first()

    if request.method == "POST":
        form = ClinicalRecordForm(request.POST, instance=registro)

        if form.is_valid():
            registro_actualizado = form.save(commit=False)

            if cita:
                evolucion_nueva = (form.cleaned_data.get("evolucion") or "").strip()
                partes_evolucion = [
                    parte for parte in (evolucion_nueva, evolucion_anterior) if parte
                ]
                registro_actualizado.evolucion = "\n\n".join(partes_evolucion)

            registro_actualizado.save()
            form.save_m2m()
            guardar_odontograma_desde_post(request, paciente)

            # Si la Historia Clínica se abrió desde una cita de Agenda,
            # marcamos únicamente que la HC fue actualizada.
            # NO modificamos el estado de asistencia.
            if cita and not cita.historia_actualizada:
                cita.historia_actualizada = True
                cita.save(update_fields=["historia_actualizada"])

            if volver_url:
                return redirect(volver_url)

            return redirect("clinical_record_detail", registro_id=registro.id)

    else:
        form = ClinicalRecordForm(instance=registro)

        fecha_evolucion = cita.fecha if cita else timezone.localdate()
        hoy = fecha_evolucion.strftime("%d/%m/%Y")
        texto_actual = evolucion_anterior

        if cita:
            tratamientos = list(dict.fromkeys(
                p.nombre for p in cita.procedimientos.all()
            ))
            if not tratamientos and cita.motivo:
                tratamientos = [cita.motivo]
            tratamientos_txt = ", ".join(tratamientos)

            nuevo_bloque = (
                f"{hoy} – Tratamiento: {tratamientos_txt}.\n"
                "Arco sup:\n"
                "Arco inf:\n"
                "Próxima cita:"
            )

            form.initial["evolucion"] = nuevo_bloque

            if not registro.motivo:
                form.initial["motivo"] = cita.motivo

        else:
            if texto_actual:
                form.initial["evolucion"] = f"{texto_actual}\n{hoy} "
            else:
                form.initial["evolucion"] = f"{hoy} "

    if not volver_url:
        volver_url = reverse("clinical_record_detail", args=[registro.id])

    return render(
        request,
        "core/clinical_record_form.html",
        {
            "form": form,
            "paciente": paciente,
            "registro": registro,
            "fecha_hoy": timezone.localdate().strftime("%d/%m/%Y"),
            "fecha_hoy_date": timezone.localdate(),
            "volver_url": volver_url,
            "appointment_id": cita.id if cita else "",
            "evolucion_anterior": evolucion_anterior if cita else "",
            "odontograma_marcas": json.dumps(obtener_marcas_odontograma(paciente)),
            "avisos_clinicos": ClinicalAlert.objects.filter(
                paciente=paciente,
                realizado=False
            ).order_by("fecha_revision", "-creado"),
        },
    )


def abrir_historia_desde_cita(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)

    cita_id = request.GET.get("appointment_id")
    next_url = request.GET.get("next", "")

    ultimo_registro = (
        ClinicalRecord.objects
        .filter(paciente=paciente)
        .order_by("-fecha", "-id")
        .first()
    )

    if ultimo_registro:
        url = reverse("clinical_record_edit", args=[ultimo_registro.id])

        params = []
        if cita_id:
            params.append(f"appointment_id={cita_id}")
        if next_url:
            params.append(f"next={next_url}")

        if params:
            url += "?" + "&".join(params)

        return redirect(url)

    url = reverse("clinical_record_new", args=[paciente.id])

    params = []
    if cita_id:
        params.append(f"appointment_id={cita_id}")
    if next_url:
        params.append(f"next={next_url}")

    if params:
        url += "?" + "&".join(params)

    return redirect(url)


def clinical_record_open_from_appointment(request, patient_id, appointment_id):
    paciente = get_object_or_404(Patient, id=patient_id)

    cita = get_object_or_404(
        Appointment.objects.prefetch_related("procedimientos"),
        id=appointment_id,
        paciente=paciente
    )

    ultimo_registro = (
        ClinicalRecord.objects.filter(paciente=paciente)
        .order_by("-fecha", "-id")
        .first()
    )

    next_url = request.GET.get("next", "")

    if ultimo_registro:
        url = reverse("clinical_record_edit", args=[ultimo_registro.id])
        params = {
            "appointment_id": cita.id,
        }
        if next_url:
            params["next"] = next_url
        return redirect(f"{url}?{urlencode(params)}")

    url = reverse("clinical_record_new", args=[paciente.id])
    params = {
        "appointment_id": cita.id,
    }
    if next_url:
        params["next"] = next_url
    return redirect(f"{url}?{urlencode(params)}")


def clinical_record_delete(request, registro_id):
    registro = get_object_or_404(ClinicalRecord, id=registro_id)
    paciente_id = registro.paciente.id

    registro.delete()

    return redirect("clinical_records_list", patient_id=paciente_id)


def clinical_record_search(request):
    query = request.GET.get("q", "").strip()

    pacientes_qs = Patient.objects.all()

    if query:
        pacientes_qs = pacientes_qs.filter(
            Q(nombre__icontains=query) |
            Q(apellido__icontains=query) |
            Q(ci__icontains=query) |
            Q(telefono__icontains=query)
        )

    pacientes_qs = pacientes_qs.order_by("apellido", "nombre")

    paginator = Paginator(pacientes_qs, 20)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(
        request,
        "core/clinical_record_search.html",
        {
            "page_obj": page_obj,
            "query": query,
        }
    )



# =========================
# 🔍 BUSCAR PACIENTE → HC
# =========================
def buscar_paciente_hc(request):
    query = request.GET.get("q", "").strip()

    if not query:
        return redirect("/pacientes/")

    patients = Patient.objects.filter(
        Q(nombre__icontains=query) |
        Q(apellido__icontains=query) |
        Q(ci__icontains=query)
    )

    if patients.count() == 1:
        patient = patients.first()
        record = ClinicalRecord.objects.filter(patient=patient).first()

        if record:
            return redirect("clinical_record_detail", id=record.id)
        else:
            return redirect("clinical_record_new", patient_id=patient.id)

    return redirect(f"/pacientes/?q={query}")


# 💰 PRESUPUESTOS

def budgets_list(request):
    presupuestos = Budget.objects.select_related("paciente").order_by("-fecha")

    return render(
        request,
        "core/budgets_list.html",
        {
            "presupuestos": presupuestos
        }
    )


def patient_budgets(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)
    next_url = request.GET.get("next", "")

    presupuestos = Budget.objects.filter(
        paciente=paciente
    ).order_by("-fecha")

    return render(request, "core/patient_budgets.html", {
        "paciente": paciente,
        "presupuestos": presupuestos,
        "next": next_url,
    })



def budget_new(request, paciente_id):
    """
    Crear un nuevo presupuesto para un paciente específico.
    """

    # 🔒 Paciente fijo (viene desde la URL)
    paciente = get_object_or_404(Patient, id=paciente_id)

    # 🔁 Conserva de dónde venimos: Agenda del día / Calendario
    next_url = request.GET.get("next") or request.POST.get("next") or ""

    patients_return_url = _patients_return_url(next_url)

    if request.method == "POST":
        diagnostico = request.POST.get("diagnostico")
        conceptos = request.POST.getlist("concepto[]")
        cantidades = request.POST.getlist("cantidad[]")
        valores = request.POST.getlist("valor[]")

        # Crear presupuesto principal
        presupuesto = Budget.objects.create(
            paciente=paciente,
            diagnostico=diagnostico,
            total=0
        )

        total_general = 0

        # Guardar ítems del presupuesto
        for concepto, cantidad, valor in zip(conceptos, cantidades, valores):
            if not concepto or concepto.strip() == "":
                continue

            cantidad = int(cantidad) if cantidad else 0
            valor = float(valor) if valor else 0
            total_item = cantidad * valor

            BudgetItem.objects.create(
                presupuesto=presupuesto,
                concepto=concepto,
                cantidad=cantidad,
                valor=valor,
                total_item=total_item
            )

            total_general += total_item

        # Actualizar total del presupuesto
        presupuesto.total = total_general
        presupuesto.save()

        messages.success(request, "Presupuesto creado correctamente.")

        # 🔁 Volver a la ficha conservando Agenda/Calendario
        if patients_return_url:
            return redirect(patients_return_url)

        url_ficha = reverse("patient_detail", args=[paciente.id])

        if next_url:
            return redirect(
                f"{url_ficha}?next={quote(next_url)}"
            )

        return redirect(url_ficha)

    # GET → mostrar formulario
    form = BudgetForm()

    return render(
        request,
        "core/budget_form.html",
        {
            "form": form,
            "paciente": paciente,
            "next": next_url,
            "patients_return_url": patients_return_url,
        }
    )


# ==========================
# EDITAR PRESUPUESTO
# ==========================



def budget_edit(request, id):
    presupuesto = get_object_or_404(Budget, id=id)
    if presupuesto.linkedreceipt_set.exists():
        messages.error(request, "Presupuesto protegido por vínculos con Cobros.")
        return redirect("budget_detail", id=id)
    next_url = request.GET.get("next") or request.POST.get("next") or ""

    if request.method == "POST":
        paciente_id = request.POST.get("paciente")
        diagnostico = request.POST.get("diagnostico", "").strip()

        if paciente_id:
            try:
                presupuesto.paciente = Patient.objects.get(id=paciente_id)
            except Patient.DoesNotExist:
                pass

        presupuesto.diagnostico = diagnostico
        presupuesto.save()

        # Borrar items viejos
        presupuesto.items.all().delete()

        conceptos = request.POST.getlist("concepto[]")
        cantidades = request.POST.getlist("cantidad[]")
        valores = request.POST.getlist("valor[]")
        subtotales = request.POST.getlist("subtotal[]")

        total_general = 0

        for c, cant, v, sub in zip(conceptos, cantidades, valores, subtotales):
            c = (c or "").strip()
            if not c:
                continue

            try:
                cantidad = int(cant) if cant else 0
            except ValueError:
                cantidad = 0

            try:
                valor = float(str(v).replace(",", ".")) if v else 0
            except ValueError:
                valor = 0

            try:
                total_item = float(str(sub).replace(",", ".")) if sub else 0
            except ValueError:
                total_item = 0

            BudgetItem.objects.create(
                presupuesto=presupuesto,
                concepto=c,
                cantidad=cantidad,
                valor=valor,
                total_item=total_item
            )

            total_general += total_item

        presupuesto.total = total_general
        presupuesto.save()

        url_ficha = reverse("patient_detail", args=[presupuesto.paciente_id])
        if next_url:
            return redirect(f"{url_ficha}?next={quote(next_url)}")
        return redirect(url_ficha)

    return render(request, "core/budget_form.html", {
        "presupuesto": presupuesto,
        "items": presupuesto.items.all(),
        "modo": "editar",
        "next": next_url,
    })


# ==========================
# ELIMINAR PRESUPUESTO
# ==========================



def budget_delete(request, id):
    presupuesto = get_object_or_404(Budget, id=id)
    if presupuesto.linkedreceipt_set.exists():
        messages.error(request, "Presupuesto protegido por vínculos con Cobros.")
        return redirect("budget_detail", id=id)
    paciente_id = presupuesto.paciente_id
    next_url = request.GET.get("next") or request.POST.get("next") or ""

    if request.method == "POST":
        presupuesto.delete()
        messages.success(request, "Presupuesto eliminado.")

    url_presupuestos = reverse("patient_budgets", args=[paciente_id])
    if next_url:
        return redirect(f"{url_presupuestos}?next={quote(next_url)}")
    return redirect(url_presupuestos)


def budget_detail(request, id):
    presupuesto = get_object_or_404(Budget, id=id)
    next_url = request.GET.get("next", "")

    return render(request, "core/budget_detail.html", {
        "presupuesto": presupuesto,
        "items": presupuesto.items.all(),
        "pagos": presupuesto.pagos.all().order_by("-id"),
        "next": next_url,
    })




# ==========================
# IMPRIMIR / PDF
# ==========================
def budget_pdf(request, id):
    presupuesto = get_object_or_404(Budget, id=id)
    items = presupuesto.items.all()

    return render(
        request,
        "core/budget_print.html",
        {
            "presupuesto": presupuesto,
            "items": items,
        }
    )


def budget_print(request, id):
    """
    Vista para imprimir / ver presupuesto en formato PDF (HTML por ahora)
    """
    presupuesto = get_object_or_404(Budget, id=id)
    items = presupuesto.items.all()

    return render(
        request,
        "core/budget_print.html",
        {
            "presupuesto": presupuesto,
            "items": items,
        }
    )

def budget_add_payment(request, id):
    presupuesto = get_object_or_404(Budget, id=id)
    if presupuesto.linkedreceipt_set.exists():
        messages.error(request, "Usá la conciliación de Cobros para este presupuesto.")
        return redirect("budget_detail", id=id)

    if request.method == "POST":
        form = BudgetPaymentForm(request.POST)

        if form.is_valid():
            pago = form.save(commit=False)
            pago.presupuesto = presupuesto

            if pago.monto <= 0:
                messages.error(request, "El monto debe ser mayor a 0.")
            elif pago.monto > presupuesto.saldo_pendiente:
                messages.error(
                    request,
                    f"El monto no puede ser mayor al saldo pendiente (${presupuesto.saldo_pendiente})."
                )
            else:
                pago.save()

                if presupuesto.estado == "pendiente":
                    presupuesto.estado = "confirmado"
                    presupuesto.save()

                messages.success(request, "Pago registrado correctamente.")
                return redirect("budget_payment_receipt", payment_id=pago.id)

    else:
        form = BudgetPaymentForm()

    return render(request, "core/budget_payment_form.html", {
        "presupuesto": presupuesto,
        "form": form,
    })


def budget_change_status(request, id):
    presupuesto = get_object_or_404(Budget, id=id)

    if request.method == "POST":
        nuevo_estado = request.POST.get("estado")

        estados_validos = [
            "pendiente",
            "confirmado",
            "en_proceso",
            "entregado",
            "cancelado",
        ]

        if nuevo_estado in estados_validos:
            presupuesto.estado = nuevo_estado
            presupuesto.save()

    return redirect("budget_detail", id=presupuesto.id)


def budget_payment_receipt(request, payment_id):
    pago = get_object_or_404(
        BudgetPayment.objects.select_related("presupuesto").prefetch_related(
            "presupuesto__ajustes",
            "presupuesto__transferencias_recibidas",
        ),
        id=payment_id,
    )
    presupuesto = pago.presupuesto

    saldo_luego_del_pago = presupuesto.total_efectivo - presupuesto.credito_recibido - sum(
        p.monto for p in presupuesto.pagos.filter(id__lte=pago.id)
    )
    saldo_luego_del_pago = max(saldo_luego_del_pago, Decimal("0.00"))

    return render(request, "core/budget_payment_receipt.html", {
        "pago": pago,
        "presupuesto": presupuesto,
        "saldo_luego_del_pago": saldo_luego_del_pago,
    })



def budget_payment_delete(request, payment_id):
    pago = get_object_or_404(BudgetPayment, id=payment_id)
    presupuesto_id = pago.presupuesto.id

    if request.method == "POST":
        pago.delete()
        messages.success(request, "Pago eliminado correctamente.")

    return redirect("budget_detail", id=presupuesto_id)


@require_POST
def budget_add_adjustment(request, id):
    presupuesto_base = get_object_or_404(Budget, id=id)
    if presupuesto_base.linkedreceipt_set.exists():
        messages.error(request, "Usá la conciliación de Cobros para este presupuesto.")
        return redirect("budget_detail", id=id)
    try:
        monto = Decimal(request.POST.get("monto", "").replace(",", "."))
    except (InvalidOperation, AttributeError):
        messages.error(request, "Ingresá un monto de ajuste válido.")
        return redirect("patient_finances", id=presupuesto_base.paciente_id)

    with transaction.atomic():
        presupuesto = (
            Budget.objects.select_for_update()
            .prefetch_related(
                "pagos", "ajustes", "transferencias_enviadas", "transferencias_recibidas"
            )
            .get(id=id)
        )
        ajuste = BudgetAdjustment(
            presupuesto=presupuesto,
            monto=monto,
            motivo=request.POST.get("motivo", "").strip(),
        )
        try:
            ajuste.full_clean()
            ajuste.save()
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, f"Ajuste de presupuesto registrado por ${monto}.")
    return redirect("patient_finances", id=presupuesto_base.paciente_id)


@require_POST
def budget_transfer_credit(request, id):
    presupuesto_base = get_object_or_404(Budget, id=id)
    if presupuesto_base.linkedreceipt_set.exists():
        messages.error(request, "Usá la conciliación de Cobros para este presupuesto.")
        return redirect("budget_detail", id=id)
    try:
        monto = Decimal(request.POST.get("monto", "").replace(",", "."))
        destino_id = int(request.POST.get("presupuesto_destino", ""))
    except (InvalidOperation, AttributeError, TypeError, ValueError):
        messages.error(request, "Completá un destino y un monto válidos.")
        return redirect("patient_finances", id=presupuesto_base.paciente_id)

    with transaction.atomic():
        ids = sorted([id, destino_id])
        bloqueados = {
            presupuesto.id: presupuesto
            for presupuesto in Budget.objects.select_for_update()
            .filter(id__in=ids)
            .prefetch_related(
                "pagos", "ajustes", "transferencias_enviadas", "transferencias_recibidas"
            )
        }
        origen = bloqueados.get(id)
        destino = bloqueados.get(destino_id)
        if not origen or not destino:
            messages.error(request, "No se encontró uno de los presupuestos seleccionados.")
            return redirect("patient_finances", id=presupuesto_base.paciente_id)

        transferencia = BudgetCreditTransfer(
            presupuesto_origen=origen,
            presupuesto_destino=destino,
            monto=monto,
            motivo=request.POST.get("motivo", "").strip(),
        )
        try:
            transferencia.full_clean()
            if monto > origen.credito_disponible:
                raise ValidationError(
                    f"El monto supera el crédito disponible (${origen.credito_disponible})."
                )
            transferencia.save()
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(
                request,
                f"Se transfirieron ${monto} del presupuesto #{origen.id} al #{destino.id}.",
            )
    return redirect("patient_finances", id=presupuesto_base.paciente_id)


# =============================
# 💵 PAGOS
# =============================
def payments_list(request):
    pagos = Payment.objects.all().order_by("-fecha")
    return render(request, "core/payments.html", {"pagos": pagos})


def payment_new(request):
    if request.method == "POST":
        form = PaymentForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("payments_list")
    else:
        form = PaymentForm()
    return render(request, "core/payment_form.html", {"form": form, "titulo": "Nuevo Pago"})


def payment_edit(request, id):
    pago = get_object_or_404(Payment, id=id)
    if request.method == "POST":
        form = PaymentForm(request.POST, instance=pago)
        if form.is_valid():
            form.save()
            return redirect("payments_list")
    else:
        form = PaymentForm(instance=pago)
    return render(request, "core/payment_form.html", {"form": form, "titulo": "Editar Pago"})


def payment_delete(request, id):
    pago = get_object_or_404(Payment, id=id)
    pago.delete()
    return redirect("payments_list")

# =============================
# 🧾 INVENTARIO
# =============================

def inventory_list(request):
    productos = Inventory.objects.all().order_by("nombre")
    return render(request, "core/inventory_list.html", {"productos": productos})


def inventory_new(request):
    if request.method == "POST":
        form = InventoryForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("inventory_list")
    else:
        form = InventoryForm()

    return render(request, "core/inventory_new.html", {"form": form})


def inventory_edit(request, pk):
    producto = get_object_or_404(Inventory, pk=pk)
    next_url = request.GET.get("next") or request.POST.get("next")

    if request.method == "POST":
        form = InventoryForm(request.POST, instance=producto)
        if form.is_valid():
            form.save()
            if next_url:
                return redirect(next_url)
            return redirect("inventory_list")
    else:
        form = InventoryForm(instance=producto)

    return render(request, "core/inventory_edit.html", {
        "form": form,
        "producto": producto,
        "next": next_url,
    })


def inventory_delete(request, pk):
    producto = get_object_or_404(Inventory, pk=pk)

    if request.method == "POST":
        producto.delete()
        return redirect("inventory_list")

    return render(
        request, 
        "core/inventory_confirmar_eliminar.html", 
        {"producto": producto}
    )

def inventory_adjust_stock(request, pk, action):
    producto = get_object_or_404(Inventory, pk=pk)
    next_url = request.POST.get("next") or request.GET.get("next") or "inventory_list"

    if request.method == "POST":
        if action == "sumar":
            producto.stock = producto.stock + 1
            producto.save()

            InventoryMovement.objects.create(
                producto=producto,
                tipo="entrada",
                cantidad=1,
                observacion="Ajuste rápido desde inventario"
            )

        elif action == "restar":
            if producto.stock > 0:
                producto.stock = producto.stock - 1
                producto.save()

                InventoryMovement.objects.create(
                    producto=producto,
                    tipo="salida",
                    cantidad=1,
                    observacion="Ajuste rápido desde inventario"
                )

    return redirect(next_url)


def inventory_history(request, pk):
    producto = get_object_or_404(Inventory, pk=pk)

    movimientos = InventoryMovement.objects.filter(
        producto=producto
    ).order_by("-fecha")

    return render(request, "core/inventory_history.html", {
        "producto": producto,
        "movimientos": movimientos,
    })

def inventory_shopping_list(request):
    from django import forms
    from django.db.models import Q
    from urllib.parse import urlencode

    faltantes = Inventory.objects.filter(stock__lte=F("stock_minimo"))
    nombres_proveedores = list(
        faltantes.exclude(proveedor__isnull=True).exclude(proveedor="")
        .order_by("proveedor").values_list("proveedor", flat=True).distinct()
    )
    proveedores = [("p:" + nombre, nombre) for nombre in nombres_proveedores]
    if faltantes.filter(Q(proveedor__isnull=True) | Q(proveedor="")).exists():
        proveedores.append(("sin_proveedor", "Sin proveedor"))
    opciones = dict(proveedores)
    proveedor = request.GET.get("proveedor", "")
    if proveedor not in opciones:
        proveedor = ""
    proveedor_nombre = opciones.get(proveedor, "Todos los proveedores")
    if proveedor == "sin_proveedor":
        faltantes = faltantes.filter(Q(proveedor__isnull=True) | Q(proveedor=""))
    elif proveedor:
        faltantes = faltantes.filter(proveedor=proveedor[2:])
    productos = list(faltantes.order_by("proveedor", "nombre"))
    guardadas = request.session.get("inventory_shopping_quantities", {})
    if not isinstance(guardadas, dict):
        guardadas = {}

    formulario = forms.Form(request.POST if request.method == "POST" else None)
    for producto in productos:
        sugerida = max(1, producto.stock_minimo - producto.stock)
        cantidad = guardadas.get(str(producto.pk), sugerida)
        if type(cantidad) is not int or not 0 <= cantidad <= 999999:
            cantidad = sugerida
        nombre = f"cantidad_{producto.pk}"
        formulario.fields[nombre] = forms.IntegerField(
            label=f"Cantidad a comprar de {producto.nombre}",
            min_value=0, max_value=999999, initial=cantidad,
            widget=forms.NumberInput(attrs={
                "class": "shopping-quantity-input", "step": "1", "inputmode": "numeric",
                "aria-label": f"Cantidad a comprar de {producto.nombre}",
            }),
            error_messages={
                "required": "Ingresá una cantidad.",
                "invalid": "Ingresá un número entero.",
                "min_value": "La cantidad no puede ser negativa.",
                "max_value": "La cantidad máxima es 999999.",
            },
        )

    if request.method == "POST" and formulario.is_valid():
        guardadas.update({
            str(producto.pk): formulario.cleaned_data[f"cantidad_{producto.pk}"]
            for producto in productos
        })
        request.session["inventory_shopping_quantities"] = guardadas
        destino = request.POST.get("proveedor_destino", proveedor)
        if destino and destino not in opciones:
            destino = proveedor
        parametros = {"guardado": "1"}
        if destino:
            parametros["proveedor"] = destino
        return redirect(f"{reverse('inventory_shopping_list')}?{urlencode(parametros)}")

    for producto in productos:
        producto.cantidad_campo = formulario[f"cantidad_{producto.pk}"]

    return render(request, "core/inventory_shopping_list.html", {
        "productos": productos,
        "proveedores": proveedores,
        "proveedor_seleccionado": proveedor,
        "proveedor_nombre": proveedor_nombre,
        "error_cantidades": formulario.is_bound and bool(formulario.errors),
        "cantidades_guardadas": request.GET.get("guardado") == "1" and not formulario.is_bound,
    })


def inventory_movement_new(request):
    if request.method == "POST":
        form = InventoryMovementForm(request.POST)

        if form.is_valid():
            movimiento = form.save(commit=False)
            producto = movimiento.producto
            cantidad = movimiento.cantidad

            if movimiento.tipo == "entrada":
                producto.stock += cantidad

            elif movimiento.tipo == "salida":
                if producto.stock < cantidad:
                    form.add_error(
                        "cantidad",
                        "No hay stock suficiente para registrar esta salida."
                    )
                    return render(request, "core/inventory_movement_form.html", {
                        "form": form,
                    })

                producto.stock -= cantidad

            producto.save()
            movimiento.save()

            return redirect("inventory_list")

    else:
        form = InventoryMovementForm()

    return render(request, "core/inventory_movement_form.html", {
        "form": form,
    })



# =============================
# 🦷 PRÓTESIS
# =============================

def protesis_list(request):
    filtro = request.GET.get("filtro", "activas")

    # Traemos todas las prótesis una sola vez. select_related evita una consulta
    # adicional por cada paciente y prefetch_related carga las órdenes en bloque.
    todas = list(
        Prosthesis.objects
        .select_related("paciente", "replacement")
        .prefetch_related("ordenes_laboratorio", "marcas_laboratorio")
        .order_by("-fecha_inicio", "-id")
    )

    activas = sum(1 for item in todas if item.estado != "entregada")
    laboratorio = sum(1 for item in todas if item.estado == "laboratorio")
    prueba = sum(1 for item in todas if item.estado == "prueba")

    from activity.middleware import manager
    from .lab_payments import select_deliveries, today
    protesis = select_deliveries(todas, filtro)

    for item in protesis:
        trabajo_mostrado = (item.trabajo or "").strip()
        if not trabajo_mostrado:
            ordenes = list(item.ordenes_laboratorio.all())
            if ordenes:
                ultima_orden = max(ordenes, key=lambda orden: orden.id or 0)
                trabajo_mostrado = ultima_orden.resumen_trabajo
        item.trabajo_mostrado = trabajo_mostrado

    return render(
        request,
        "core/protesis_list.html",
        {
            "sonrisar_manager": manager(request.user),
            "hoy_lab": today().isoformat(),
            "protesis": protesis,
            "filtro": filtro,
            "activas": activas,
            "laboratorio": laboratorio,
            "prueba": prueba,
            "balance_ids": [item.pk for item in todas],
            "estados_protesis": Prosthesis._meta.get_field("estado").choices,
            "etapas_protesis": Prosthesis._meta.get_field("etapa").choices,
        },
    )

@require_POST
def protesis_cambiar_estado(request, id):
    protesis = get_object_or_404(Prosthesis, id=id)
    nuevo_estado = request.POST.get("estado", "")
    estados_validos = {
        valor for valor, _ in Prosthesis._meta.get_field("estado").choices
    }
    if nuevo_estado in estados_validos:
        protesis.estado = nuevo_estado
        protesis.save(update_fields=["estado"])
    else:
        messages.error(request, "Estado de prótesis no válido.")

    filtro = request.POST.get("filtro", "activas")
    if filtro not in {"activas", "entregadas", "todas", "lab_sin_marcar", "lab_pagadas", "lab_pendientes"}:
        filtro = "activas"
    return redirect(f"{reverse('protesis_list')}?{urlencode({'filtro': filtro})}")


@require_POST
def protesis_cambiar_etapa(request, id):
    protesis = get_object_or_404(Prosthesis, id=id)
    nueva_etapa = request.POST.get("etapa", "")
    etapas_validas = {
        valor for valor, _ in Prosthesis._meta.get_field("etapa").choices
    }
    if nueva_etapa in etapas_validas:
        protesis.etapa = nueva_etapa
        protesis.save(update_fields=["etapa"])
    else:
        messages.error(request, "Etapa de prótesis no válida.")

    filtro = request.POST.get("filtro", "activas")
    if filtro not in {"activas", "entregadas", "todas", "lab_sin_marcar", "lab_pagadas", "lab_pendientes"}:
        filtro = "activas"
    return redirect(f"{reverse('protesis_list')}?{urlencode({'filtro': filtro})}")


def protesis_activas_informe(request):
    protesis = list(
        Prosthesis.objects
        .exclude(estado="entregada")
        .select_related("paciente")
        .prefetch_related("ordenes_laboratorio")
        .order_by("fecha_retorno", "fecha_inicio", "id")
    )
    for item in protesis:
        ordenes = list(item.ordenes_laboratorio.all())
        ultima_orden = max(ordenes, key=lambda orden: orden.id or 0) if ordenes else None
        item.fecha_envio_informe = ultima_orden.fecha_envio if ultima_orden else None
        item.fecha_solicitada_informe = ultima_orden.fecha_entrega_prometida if ultima_orden else None
        item.hora_solicitada_informe = ultima_orden.hora_entrega_solicitada if ultima_orden else None
        trabajo_mostrado = (item.trabajo or "").strip()
        if not trabajo_mostrado and ultima_orden:
            trabajo_mostrado = ultima_orden.resumen_trabajo
        item.trabajo_mostrado = trabajo_mostrado

    return render(request, "core/protesis_activas_informe.html", {
        "protesis": protesis,
        "fecha": localdate(),
    })


def protesis_new(request):
    from .agenda_links import save_new
    if request.method == "POST":
        form = ProsthesisForm(request.POST)

        if form.is_valid() and save_new(form, request.POST):
            return redirect("protesis_list")
    else:
        form = ProsthesisForm()

    return render(
        request,
        "core/protesis_form.html",
        {
            "form": form,
            "titulo": "Nueva Prótesis",
            "new_prosthesis": True,
        }
    )


def protesis_edit(request, id):
    protesis = get_object_or_404(Prosthesis, id=id)

    if request.method == "POST":
        form = ProsthesisForm(request.POST, instance=protesis)
        if form.is_valid():
            form.save()
            return redirect("protesis_list")
    else:
        form = ProsthesisForm(instance=protesis)

    return render(
        request,
        "core/protesis_form.html",
        {"form": form, "titulo": "Editar Prótesis"},
    )


def protesis_delete(request, id):
    protesis = get_object_or_404(Prosthesis, id=id)
    protesis.delete()
    return redirect("protesis_list")


def protesis_detail(request, id):
    from activity.middleware import manager
    protesis = get_object_or_404(Prosthesis, id=id)

    ordenes = protesis.ordenes_laboratorio.all().order_by("-id")

    return render(
        request,
        "core/protesis_detail.html",
        {
            "protesis": protesis,
            "sonrisar_manager": manager(request.user),
            "ordenes": ordenes,
        }
    )


def protesis_print(request, id):
    protesis = get_object_or_404(Prosthesis, id=id)

    return render(
        request,
        "core/protesis_print.html",
        {
            "protesis": protesis
        }
    )


# =============================
# 🧪 ORDENES DE LABORATORIO
# =============================


def _configuracion_inicial_orden(protesis):
    """
    Precarga la orden según el tipo y el trabajo principal de la prótesis.
    No bloquea campos: el usuario puede modificar o desmarcar lo propuesto.
    """
    tipo = (protesis.tipo_protesis or "").strip()

    initial = {
        "estado": "pendiente",
        "odontologo": "Dr. Rodrigo Suma",
    }

    mapa_trabajos = {
        "protesis_completa": "protesis_completa",
        "prótesis completa": "protesis_completa",
        "parcial_cromo": "parcial_cromo",
        "prótesis parcial cromo": "parcial_cromo",
        "parcial cromo": "parcial_cromo",
        "parcial_acrilica": "parcial_acrilica",
        "prótesis parcial acrílica": "parcial_acrilica",
        "parcial acrílica": "parcial_acrilica",
        "protesis_flexible": "protesis_flexible",
        "prótesis flexible": "protesis_flexible",
        "provisorio_placa": "provisorio_placa",
        "provisorio a placa": "provisorio_placa",
        "corona_unitaria": "corona_unitaria",
        "corona unitaria": "corona_unitaria",
        "puente_fijo": "puente_fijo",
        "puente fijo": "puente_fijo",
        "jacket": "jacket",
        "perno_munon": "perno_metalico",
        "perno muñón": "perno_metalico",
        "perno metálico": "perno_metalico",
        "incrustacion": "incrustacion",
        "incrustación": "incrustacion",
        "provisorio_fijo": "provisorio_fijo",
        "provisorio fijo": "provisorio_fijo",
        "contencion": "contencion",
        "contención": "contencion",
        "placa_neuromiorrelajante": "placa_relajacion",
        "placa neuromiorrelajante": "placa_relajacion",
        "placa de relajación": "placa_relajacion",
        "reparacion": "reparacion",
        "reparación": "reparacion",
        "rebase": "rebasado",
        "rebasado": "rebasado",
        "agregado_diente": "agregado_diente",
        "agregado de diente": "agregado_diente",
        "agregado_gancho": "agregado_gancho",
        "agregado de gancho": "agregado_gancho",
    }

    trabajos = protesis.trabajos_detalle
    campos_trabajo = set()
    arcadas = set()
    for item in trabajos:
        campo_trabajo = mapa_trabajos.get((item.get("trabajo") or "").lower())
        if campo_trabajo:
            initial[campo_trabajo] = True
            campos_trabajo.add(campo_trabajo)
        if item.get("arcada"):
            arcadas.add(item["arcada"])

    # Si el caso tiene una parte superior y otra inferior, la orden se envía
    # como "Ambas"; sigue siendo totalmente editable antes de guardar.
    if "ambas" in arcadas or {"superior", "inferior"}.issubset(arcadas):
        initial["arcada"] = "ambas"
    elif len(arcadas) == 1:
        initial["arcada"] = arcadas.pop()

    # Propuestas habituales, siempre editables.
    if "parcial_cromo" in campos_trabajo:
        initial["solicita_cromo"] = True
    if campos_trabajo & {"rebasado", "reparacion", "agregado_diente", "agregado_gancho"}:
        initial["protesis_a_reparar"] = True

    if tipo == "fija":
        grupo = "fija"
    elif tipo == "ortodoncia":
        grupo = "otros"
    elif tipo == "reparacion":
        grupo = "removible"
    else:
        grupo = "removible"

    return initial, grupo


def _grupo_orden_existente(orden, protesis):
    if any([
        orden.corona_unitaria, orden.corona, orden.puente_fijo,
        orden.jacket, orden.perno_metalico, orden.incrustacion,
        orden.provisorio_fijo,
    ]):
        return "fija"

    if any([orden.contencion, orden.placa_relajacion]):
        return "otros"

    if protesis.tipo_protesis == "fija":
        return "fija"
    if protesis.tipo_protesis == "ortodoncia":
        return "otros"
    return "removible"


def orden_laboratorio_nueva(request, protesis_id):
    protesis = get_object_or_404(
        Prosthesis.objects.select_related("paciente"),
        id=protesis_id,
    )

    initial, grupo_activo = _configuracion_inicial_orden(protesis)

    if request.method == "POST":
        form = OrdenLaboratorioForm(request.POST)

        if form.is_valid():
            orden = form.save(commit=False)
            orden.protesis = protesis
            orden.save()

            protesis.trabajo = orden.resumen_trabajo
            protesis.save(update_fields=["trabajo"])

            return redirect("protesis_detail", id=protesis.id)

        grupo_activo = request.POST.get("grupo_activo", grupo_activo)
    else:
        form = OrdenLaboratorioForm(initial=initial)

    return render(
        request,
        "core/orden_laboratorio_form.html",
        {
            "form": form,
            "protesis": protesis,
            "titulo": "Nueva Orden de Laboratorio",
            "grupo_activo": grupo_activo,
            "trabajo_principal": protesis.trabajo,
        },
    )


def orden_laboratorio_detalle(request, orden_id):
    orden = get_object_or_404(
        OrdenLaboratorio.objects.select_related("protesis__paciente"),
        id=orden_id,
    )

    return render(
        request,
        "core/orden_laboratorio_detalle.html",
        {
            "orden": orden,
            "protesis": orden.protesis,
            "grupo_activo": _grupo_orden_existente(orden, orden.protesis),
        },
    )


def orden_laboratorio_editar(request, orden_id):
    orden = get_object_or_404(
        OrdenLaboratorio.objects.select_related("protesis__paciente"),
        id=orden_id,
    )
    protesis = orden.protesis
    grupo_activo = _grupo_orden_existente(orden, protesis)

    if request.method == "POST":
        form = OrdenLaboratorioForm(request.POST, instance=orden)

        if form.is_valid():
            orden = form.save()
            protesis.trabajo = orden.resumen_trabajo
            protesis.save(update_fields=["trabajo"])
            return redirect("protesis_detail", id=protesis.id)

        grupo_activo = request.POST.get("grupo_activo", grupo_activo)
    else:
        form = OrdenLaboratorioForm(instance=orden)

    return render(
        request,
        "core/orden_laboratorio_form.html",
        {
            "form": form,
            "protesis": protesis,
            "titulo": "Editar Orden de Laboratorio",
            "grupo_activo": grupo_activo,
            "trabajo_principal": protesis.trabajo,
        },
    )


def orden_laboratorio_print(request, orden_id):
    orden = get_object_or_404(
        OrdenLaboratorio.objects.select_related("protesis__paciente"),
        id=orden_id,
    )
    protesis = orden.protesis

    return render(
        request,
        "core/orden_laboratorio_print.html",
        {
            "orden": orden,
            "protesis": protesis,
            "grupo_activo": _grupo_orden_existente(orden, protesis),
        },
    )


# -----------------------------
# AGENDA: MES / SEMANA / DÍA
# -----------------------------

# ============================
# AGENDA DEL DÍA — COMPLETO
# ============================


def generar_horarios():
    """Genera horarios cada 30 minutos de 09:00 a 20:00"""
    hora = time(9, 0)
    lista = []
    for i in range(0, 22):  # 9:00 → 19:00
        lista.append(time(hora.hour, hora.minute))
        # avanzar 30 min
        total_min = hora.hour * 60 + hora.minute + 30
        hora = time(total_min // 60, total_min % 60)
    return lista

def horarios_para_fecha(fecha):
    """Inicios cada 15 minutos; la duración determina el intervalo reservado."""
    return [time(h, m) for h in range(9, 20) for m in (0, 15, 30, 45)]


def bloque_para_fecha(hora, fecha):
    horarios = horarios_para_fecha(fecha)
    # Conservar la hora exacta de citas antiguas fuera del horario habilitado.
    if hora < horarios[0] or hora > horarios[-1]:
        return hora
    return max(h for h in horarios if h <= hora)


def floor_to_30_minutes(hora_obj):
    """
    Redondea hacia abajo una hora al bloque de 30 min.
    Ej:
    10:00 -> 10:00
    10:15 -> 10:00
    10:29 -> 10:00
    10:30 -> 10:30
    10:45 -> 10:30
    """
    total_min = hora_obj.hour * 60 + hora_obj.minute
    bloque_min = (total_min // 30) * 30
    return time(bloque_min // 60, bloque_min % 60)


def agrupar_citas_por_bloque(citas, mixto=False):
    """
    Devuelve un diccionario:
    {
        hora_bloque: [cita1, cita2, ...]
    }
    ordenadas por hora real.
    """
    citas_por_bloque = {}

    for cita in citas:
        bloque = bloque_para_fecha(cita.hora, cita.fecha) if mixto else floor_to_30_minutes(cita.hora)

        if bloque not in citas_por_bloque:
            citas_por_bloque[bloque] = []

        citas_por_bloque[bloque].append(cita)

    for bloque in citas_por_bloque:
        citas_por_bloque[bloque].sort(key=lambda c: c.hora)

    return citas_por_bloque



def _decimal_seguro(valor, defecto="0"):
    try:
        if valor is None or valor == "":
            return Decimal(str(defecto))
        return Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(str(defecto))


def obtener_total_cobrable_paciente_desde_pro(paciente, fecha_hasta=None):
    """
    Total de cargos del paciente en Sonrisar Pro.
    Esto NO descuenta pagos. Los pagos se descuentan desde Sonrisar Cobros.
    """
    citas_qs = (
        Appointment.objects
        .filter(paciente=paciente)
        .exclude(estado="cancelado")
    )

    if fecha_hasta:
        citas_qs = citas_qs.filter(fecha__lte=fecha_hasta)

    total = Decimal("0")

    for monto in citas_qs.values_list("monto_total", flat=True):
        total += _decimal_seguro(monto)

    return total


def _resumen_cobros_pacientes_bulk_sin_transferencias(patient_ids):
    """Consulta pagos en lotes acotados para no exceder el límite de la URL."""
    ids = []
    for value in patient_ids:
        try:
            patient_id = int(value)
        except (TypeError, ValueError):
            continue
        if patient_id not in ids:
            ids.append(patient_id)

    resumenes = {}
    for inicio in range(0, len(ids), 100):
        resumenes.update(_consultar_resumen_cobros_pacientes_lote(ids[inicio:inicio + 100]))
    return resumenes


def _consultar_resumen_cobros_pacientes_lote(patient_ids):
    """
    Consulta Sonrisar Cobros en bloque para varios pacientes.

    Producción:
    - Usa únicamente SONRISAR_COBROS_BASE_URL.

    Desarrollo local (DEBUG=True):
    - Consulta la base configurada (normalmente http://127.0.0.1:8001).
    - Consulta también Cobros de producción para conservar el historial real.
    - Para cada paciente toma el MAYOR total pagado entre ambas fuentes.
      No suma los importes, evitando duplicar pagos presentes en las dos bases.

    Rendimiento:
    - Máximo 2 consultas HTTP por lote en desarrollo.
    - 1 sola consulta HTTP por lote en producción.
    - Nunca hace una consulta por paciente/cita.
    """
    patient_ids_limpios = []

    for patient_id in patient_ids:
        try:
            patient_id_int = int(patient_id)
        except (TypeError, ValueError):
            continue

        if patient_id_int not in patient_ids_limpios:
            patient_ids_limpios.append(patient_id_int)

    if not patient_ids_limpios:
        return {}

    cobros_api_path = getattr(
        settings,
        "SONRISAR_COBROS_API_RESUMEN_PACIENTES_PATH",
        "/pagos/api/resumen-pacientes/"
    )

    patient_ids_param = ",".join(str(x) for x in patient_ids_limpios)

    def consultar_fuente(base_url):
        base_url = (base_url or "").strip().rstrip("/")

        if not base_url:
            return None, "URL de Sonrisar Cobros vacía."

        api_url = (
            f"{base_url}"
            f"{cobros_api_path}"
            f"?{urlencode({'patient_ids': patient_ids_param})}"
        )

        try:
            response = requests.get(api_url, timeout=10)
            response.raise_for_status()
            data = response.json()

            if not isinstance(data, dict) or data.get("ok") is not True:
                raise ValueError(
                    "Respuesta inválida de Cobros"
                )

            resumenes = {}

            if not isinstance(data.get("pacientes"), list):
                raise ValueError("Respuesta de Cobros sin lista de pacientes.")

            for item in data["pacientes"]:
                patient_id = item.get("patient_id")

                if patient_id is None:
                    continue

                try:
                    patient_id = int(patient_id)
                except (TypeError, ValueError):
                    continue

                total_pagado = Decimal(str(item["total_pagado"]))
                if not total_pagado.is_finite():
                    raise ValueError("Total pagado inválido en Sonrisar Cobros.")

                resumenes[patient_id] = {
                    "ok": True,
                    "total_pagado": total_pagado,
                    "tipo_pago": item.get("tipo_pago", "pagado"),
                    "cantidad_pagos": int(
                        item.get("cantidad_pagos", 0) or 0
                    ),
                    "error": None,
                }

            # La API incluye también a pacientes sin pagos con total explícito 0.
            # Un paciente omitido no equivale a un paciente que no pagó.
            if any(patient_id not in resumenes for patient_id in patient_ids_limpios):
                raise ValueError("Respuesta incompleta de Sonrisar Cobros.")

            return resumenes, None

        except Exception as e:
            print(
                "ERROR CONECTANDO COBROS:",
                base_url,
                str(e)
            )
            return None, str(e)

    base_configurada = getattr(
        settings,
        "SONRISAR_COBROS_BASE_URL",
        (
            "http://127.0.0.1:8001"
            if settings.DEBUG
            else "https://sonrisar-cobros-1.onrender.com"
        )
    ).rstrip("/")

    if not settings.DEBUG:
        resumenes, error = consultar_fuente(base_configurada)

        if resumenes is not None:
            return resumenes

        return {
            patient_id: {
                "ok": False,
                "total_pagado": Decimal("0"),
                "tipo_pago": "pagado",
                "cantidad_pagos": 0,
                "error": (
                    "No fue posible conectar con Sonrisar Cobros: "
                    f"{error}"
                ),
            }
            for patient_id in patient_ids_limpios
        }

    base_produccion = "https://sonrisar-cobros-1.onrender.com"

    fuentes = []
    for base_url in (base_configurada, base_produccion):
        normalizada = (base_url or "").strip().rstrip("/")
        if normalizada and normalizada not in fuentes:
            fuentes.append(normalizada)

    resultados_validos = []
    errores = []

    for base_url in fuentes:
        resumenes, error = consultar_fuente(base_url)

        if resumenes is not None:
            resultados_validos.append(resumenes)
        elif error:
            errores.append(f"{base_url}: {error}")

    if not resultados_validos:
        detalle_error = " | ".join(errores) or "Sin respuesta de Cobros."

        return {
            patient_id: {
                "ok": False,
                "total_pagado": Decimal("0"),
                "tipo_pago": "pagado",
                "cantidad_pagos": 0,
                "error": (
                    "No fue posible conectar con ninguna fuente "
                    f"de Sonrisar Cobros: {detalle_error}"
                ),
            }
            for patient_id in patient_ids_limpios
        }

    combinados = {}

    for patient_id in patient_ids_limpios:
        candidatos = [
            resumen.get(
                patient_id,
                {
                    "ok": True,
                    "total_pagado": Decimal("0"),
                    "tipo_pago": "pagado",
                    "cantidad_pagos": 0,
                    "error": None,
                }
            )
            for resumen in resultados_validos
        ]

        mejor = max(
            candidatos,
            key=lambda item: _decimal_seguro(
                item.get("total_pagado", 0)
            )
        )

        total_mayor = _decimal_seguro(
            mejor.get("total_pagado", 0)
        )

        cantidad_mayor = max(
            int(item.get("cantidad_pagos", 0) or 0)
            for item in candidatos
        )

        tipo_pago = (
            "sena"
            if any(
                item.get("tipo_pago") == "sena"
                for item in candidatos
            )
            else mejor.get("tipo_pago", "pagado")
        )

        combinados[patient_id] = {
            "ok": True,
            "total_pagado": total_mayor,
            "tipo_pago": tipo_pago,
            "cantidad_pagos": cantidad_mayor,
            "error": None,
        }

    return combinados


def obtener_resumen_cobros_paciente(paciente):
    """
    Compatibilidad para pantallas que consultan un solo paciente.
    Internamente usa la consulta rápida agrupada.
    """
    resumenes = obtener_resumen_cobros_pacientes_bulk([paciente.id])
    return resumenes.get(paciente.id, {
        "ok": False,
        "total_pagado": Decimal("0"),
        "tipo_pago": "pagado",
        "cantidad_pagos": 0,
        "error": "No fue posible obtener pagos de Cobros.",
    })


def obtener_deuda_total_paciente_desde_pro(paciente, fecha_hasta=None):
    """
    Deuda real del paciente:
    total cobrable en Sonrisar Pro - total pagado/señado en Sonrisar Cobros.
    """
    total_cobrable = obtener_total_cobrable_paciente_desde_pro(
        paciente,
        fecha_hasta=fecha_hasta,
    )

    resumen_cobros = obtener_resumen_cobros_paciente(paciente)
    total_pagado = resumen_cobros.get("total_pagado", Decimal("0"))

    saldo = total_cobrable - total_pagado

    if saldo < 0:
        saldo = Decimal("0")

    return saldo


def obtener_saldo_tratamiento(cita_actual):
    """
    Compatibilidad con código viejo.
    Ya no se heredan saldos por motivo/cita porque eso duplicaba deuda.
    """
    if not cita_actual or not cita_actual.paciente_id:
        return Decimal("0")

    return obtener_deuda_total_paciente_desde_pro(
        cita_actual.paciente,
        fecha_hasta=cita_actual.fecha,
    )


def _obtener_pagos_cobros_citas_bulk(appointment_ids, base_url=None):
    """
    Consulta Sonrisar Cobros una sola vez para varias citas.
    Si falla, devuelve None para que se use el método viejo.

    base_url es opcional:
    - None conserva exactamente el origen habitual configurado.
    - En desarrollo puede usarse para consultar Cobros local solo para
      las citas visibles del día, sin alterar deudas históricas.
    """

    appointment_ids_limpios = []

    for appointment_id in appointment_ids:
        try:
            appointment_id_int = int(appointment_id)
        except (TypeError, ValueError):
            continue

        if appointment_id_int not in appointment_ids_limpios:
            appointment_ids_limpios.append(appointment_id_int)

    if not appointment_ids_limpios:
        return {}

    if base_url:
        cobros_base_url = base_url.rstrip("/")
    else:
        cobros_base_url = getattr(
            settings,
            "SONRISAR_COBROS_BASE_URL",
            "http://127.0.0.1:8001"
        ).rstrip("/")

    cobros_api_path = getattr(
        settings,
        "SONRISAR_COBROS_API_RESUMEN_CITAS_PATH",
        "/pagos/api/resumen-citas/"
    )

    api_url = (
        f"{cobros_base_url}"
        f"{cobros_api_path}"
        f"?{urlencode({'appointment_ids': ','.join(str(x) for x in appointment_ids_limpios)})}"
    )

    try:
        response = requests.get(api_url, timeout=6)
        response.raise_for_status()
        data = response.json()

        if not data.get("ok"):
            return None

        resumenes = {}

        for item in data.get("citas", []):
            appointment_id = item.get("appointment_id")

            try:
                appointment_id = int(appointment_id)
            except (TypeError, ValueError):
                continue

            resumenes[appointment_id] = {
                "tiene_pago": _decimal_seguro(item.get("total_pagado", 0)) > 0,
                "total_pagado": str(item.get("total_pagado", "0")),
                "tipo_pago": item.get("tipo_pago", "pagado"),
                "pagos": item.get("pagos", []),
                "devoluciones": item.get("devoluciones", []),
                "error": None,
            }

        return resumenes

    except Exception as e:
        print("ERROR COBROS BULK CITAS:", str(e))
        return None


def _combinar_pagos_citas(*fuentes):
    """Une Cobros local y web sin duplicar una misma cita."""
    combinados = {}

    for fuente in fuentes:
        if not fuente:
            continue

        for appointment_id, pago_info in fuente.items():
            actual = combinados.get(appointment_id)
            total_nuevo = _decimal_seguro(pago_info.get("total_pagado", 0))
            total_actual = _decimal_seguro(
                actual.get("total_pagado", 0) if actual else 0
            )

            if actual is None or total_nuevo > total_actual:
                combinados[appointment_id] = pago_info

    return combinados


def _obtener_contexto_financiero_citas(citas_dia, fecha):
    """
    Calcula pagos, deuda y saldo a favor de forma cronológica por paciente.
    Usa consulta rápida a Cobros. Si falla, vuelve al método anterior cita por cita.
    """

    contextos = {}

    total_citas_procesadas = 0

    pacientes_ids = []
    pacientes_por_id = {}

    for cita in citas_dia:
        if cita.paciente_id not in pacientes_ids:
            pacientes_ids.append(cita.paciente_id)
            pacientes_por_id[cita.paciente_id] = cita.paciente

    citas_por_paciente = {}
    appointment_ids = []

    for patient_id in pacientes_ids:
        paciente = pacientes_por_id[patient_id]

        citas_paciente = list(
            Appointment.objects
            .filter(
                paciente=paciente,
                fecha__lte=fecha
            )
            .exclude(estado="cancelado")
            .select_related("paciente")
            .prefetch_related("procedimientos")
            .order_by("fecha", "hora", "id")
        )

        total_citas_procesadas += len(citas_paciente)

        citas_por_paciente[patient_id] = citas_paciente

        for cita in citas_paciente:
            appointment_ids.append(cita.id)


    # Pagos históricos desde la fuente configurada.
    pagos_bulk = _obtener_pagos_cobros_citas_bulk(appointment_ids)

    # En desarrollo local combinamos el historial real de Cobros web con los
    # pagos de Cobros local. Si una cita está en ambos, conservamos el total
    # mayor para evitar duplicar importes.
    if settings.DEBUG:
        pagos_web = _obtener_pagos_cobros_citas_bulk(
            appointment_ids,
            base_url="https://sonrisar-cobros-1.onrender.com",
        )
        pagos_bulk = _combinar_pagos_citas(pagos_bulk, pagos_web)

    from .models import PatientCreditTransfer
    eventos = {}
    for movimiento in PatientCreditTransfer.objects.filter(
        Q(origen_id__in=pacientes_ids) | Q(destino_id__in=pacientes_ids),
        creado__date__lte=fecha,
    ).order_by("creado", "id"):
        dia = timezone.localtime(movimiento.creado).date()
        eventos.setdefault(movimiento.origen_id, []).append((dia, -movimiento.monto))
        eventos.setdefault(movimiento.destino_id, []).append((dia, movimiento.monto))

    for patient_id, citas_paciente in citas_por_paciente.items():

        deuda_acumulada = Decimal("0")
        saldo_a_favor_disponible = Decimal("0")
        movimientos = iter(eventos.get(patient_id, []))
        siguiente = next(movimientos, None)

        for cita in citas_paciente:
            # Una salida reduce crédito disponible, aunque el pago original
            # aparezca más adelante en la secuencia de citas.
            while siguiente is not None and siguiente[0] <= cita.fecha:
                neto = saldo_a_favor_disponible - deuda_acumulada + siguiente[1]
                saldo_a_favor_disponible = max(neto, Decimal("0"))
                deuda_acumulada = max(-neto, Decimal("0"))
                siguiente = next(movimientos, None)
            monto_cita = _decimal_seguro(cita.monto_total)

            if pagos_bulk is not None:
                pago_info = pagos_bulk.get(cita.id, {
                    "tiene_pago": False,
                    "total_pagado": "0",
                    "tipo_pago": "pagado",
                    "pagos": [],
                    "error": None,
                })
            else:
                pago_info = obtener_pago_cobros_cita(
                    appointment_id=cita.id,
                    patient_id=patient_id
                )

            pago_cita = _decimal_seguro(
                pago_info.get("total_pagado", 0)
            )

            tiene_pago_cita = pago_cita > 0

            saldo_usado = Decimal("0")
            saldo_generado = Decimal("0")

            if monto_cita > 0:
                deuda_acumulada += monto_cita

            # IMPORTANTE:
            # Si esta cita tiene un pago propio en Sonrisar Cobros,
            # ese pago se aplica primero a la cita actual y NO consume
            # un saldo a favor generado por pagos anteriores.
            #
            # El saldo previo solamente se utiliza cuando la cita
            # no tiene ningún pago propio registrado.
            if pago_cita > 0:
                if deuda_acumulada > 0:
                    if pago_cita >= deuda_acumulada:
                        sobra = pago_cita - deuda_acumulada
                        deuda_acumulada = Decimal("0")

                        if sobra > 0:
                            saldo_generado = sobra
                            saldo_a_favor_disponible += sobra
                    else:
                        deuda_acumulada -= pago_cita
                else:
                    saldo_generado = pago_cita
                    saldo_a_favor_disponible += pago_cita

            # Después de aplicar el pago propio de la cita, si todavía queda
            # parte del monto sin cubrir, recién entonces se puede usar el
            # saldo a favor previo. Esto permite una cita mixta:
            # parte pagada aparte + parte cubierta por el presupuesto.
            if deuda_acumulada > 0 and saldo_a_favor_disponible > 0:
                saldo_usado = min(
                    saldo_a_favor_disponible,
                    deuda_acumulada
                )
                deuda_acumulada -= saldo_usado
                saldo_a_favor_disponible -= saldo_usado

            pagos_cita = pago_info.get("pagos", []) or []
            ultimo_pago_id = pagos_cita[0].get("id") if pagos_cita else None

            contextos[cita.id] = {
                "pago_cita": pago_cita,
                "detalle_pago_cita": pago_info,
                "tiene_pago_cita": tiene_pago_cita,
                "tipo_pago": pago_info.get("tipo_pago", "pagado"),
                "ultimo_pago_id": ultimo_pago_id,
                "tiene_cobro_agrupado": any(
                    pago.get("es_agrupado") and pago.get("patient_id") == patient_id
                    and _decimal_seguro(pago.get("monto", 0)) > 0
                    for pago in pagos_cita
                ),
                "deuda_cita": deuda_acumulada,
                "saldo_usado": saldo_usado,
                "saldo_generado": saldo_generado,
                "saldo_a_favor_restante": saldo_a_favor_disponible,
                "tiene_saldo_generado": saldo_generado > 0,
                "usa_saldo_a_favor": saldo_usado > 0 and not tiene_pago_cita,
                "cobros_error": pago_info.get("error"),
            }

    return contextos


def _monto_pendiente_agrupable(monto_total, pago_cita, deuda_cita):
    """El cobro agrupado se registra por cita, no por toda la deuda histórica."""
    cero = Decimal("0")
    pendiente_propio = max(cero, monto_total - max(cero, pago_cita))
    return min(pendiente_propio, max(cero, deuda_cita))


def _armar_cita_agenda_rapida(cita, contextos_financieros):
    contexto_financiero = contextos_financieros.get(cita.id, {})

    edad = calcular_edad(cita.paciente.fecha_nacimiento)

    monto_total = _decimal_seguro(cita.monto_total)
    pago_cita = _decimal_seguro(contexto_financiero.get("pago_cita", 0))
    deuda_cita = _decimal_seguro(contexto_financiero.get("deuda_cita", 0))
    saldo_generado = _decimal_seguro(contexto_financiero.get("saldo_generado", 0))
    saldo_usado = _decimal_seguro(contexto_financiero.get("saldo_usado", 0))
    saldo_a_favor_restante = _decimal_seguro(
        contexto_financiero.get("saldo_a_favor_restante", 0)
    )

    tiene_pago_cita = pago_cita > 0
    tiene_monto = monto_total > 0
    cita_atendida = cita.estado == "asistio"

    tiene_entrega_parcial = tiene_pago_cita and deuda_cita > 0
    cita_pagada_visual = tiene_monto and deuda_cita <= 0

    # El distintivo de la agenda debe reflejar el saldo que el paciente tiene
    # disponible en este momento, no solamente el excedente generado por esta
    # cita. Así el crédito sigue visible en las citas posteriores hasta usarse.
    tiene_saldo_generado = saldo_generado > 0
    tiene_saldo_a_favor = saldo_a_favor_restante > 0
    usa_saldo_a_favor = saldo_usado > 0
    es_pago_mixto = tiene_pago_cita and saldo_usado > 0

    mostrar_pago_cobros = (
        tiene_pago_cita
        or tiene_saldo_generado
        or usa_saldo_a_favor
        or (cita_atendida and cita_pagada_visual)
    )

    if tiene_saldo_generado:
        tipo_pago_visual = "saldo_a_favor"
    elif es_pago_mixto:
        tipo_pago_visual = "mixto"
    elif usa_saldo_a_favor:
        tipo_pago_visual = "saldo_usado"
    elif tiene_entrega_parcial:
        tipo_pago_visual = "sena"
    elif cita_pagada_visual:
        tipo_pago_visual = "pagado"
    else:
        tipo_pago_visual = "pendiente"

    ultimo_pago_id = contexto_financiero.get("ultimo_pago_id")
    # El recibo se abre en Sonrisar Cobros LOCAL, sin modificar la URL
    # usada por las APIs ni el flujo actual del botón Cobrar.
    cobros_recibos_base_url = getattr(
        settings,
        "SONRISAR_COBROS_BASE_URL",
        "http://127.0.0.1:8001"
    ).rstrip("/")
    recibo_url = ""
    if ultimo_pago_id:
        recibo_url = f"{cobros_recibos_base_url}/pagos/{ultimo_pago_id}/recibo/"

        ci_paciente = (cita.paciente.ci or "").strip()
        if ci_paciente:
            recibo_url += "?" + urlencode({"ci": ci_paciente})

    desglose = list(cita.desglose_tratamientos.all())
    importes_pendientes = (any(d.importe is None for d in desglose) if desglose else cita.monto_total is None)
    if desglose:
        from .comisiones_geisha import fondos_desglosados
        for linea in desglose:
            linea.cobrado_identificado = fondos_desglosados(
                linea, cita, desglose, pago_cita, contexto_financiero.get("detalle_pago_cita", {}), [])
            linea.pendiente_identificado = max((linea.importe or Decimal("0")) - linea.cobrado_identificado, Decimal("0"))

    return {
        "id": cita.id,
        "patient_id": cita.paciente.id,
        "hora_real": cita.hora,
        "hora_fin": cita.hora_fin,
        "duracion": cita.duracion,
        "odontologo": cita.profesionales_nombres,
        "desglose": desglose,
        "importes_pendientes": importes_pendientes,
        "sin_costo_confirmado": bool(desglose and not importes_pendientes and monto_total == 0),
        "paciente": f"{cita.paciente.apellido}, {cita.paciente.nombre}",
        "es_primera_vez": cita.id == getattr(cita, "primera_cita_id", None),
        "edad": edad,
        "motivo": cita.motivo,
        "motivo_slug": slugify(cita.motivo or ""),
        "procedimientos": [p.nombre for p in cita.procedimientos.all()],
        "estado": cita.get_estado_display(),
        "estado_slug": cita.estado,
        "historia_actualizada": cita.historia_actualizada,
        "pagado": cita_pagada_visual,
        "tiene_pago_cobros": mostrar_pago_cobros,
        "tiene_pago_directo": tiene_pago_cita,
        "total_pagado": str(pago_cita),
        "total_pagado_paciente": str(pago_cita),
        "tipo_pago": tipo_pago_visual,
        "monto_total": monto_total,
        "total_cobrable_paciente": monto_total,
        "debe": deuda_cita,
        "monto_agrupable": Decimal("0") if desglose and importes_pendientes else _monto_pendiente_agrupable(monto_total, pago_cita, deuda_cita),
        "deuda_cita": deuda_cita,
        "deuda_total_paciente": deuda_cita,
        "saldo_a_favor": saldo_a_favor_restante,
        "saldo_a_favor_restante": saldo_a_favor_restante,
        "saldo_usado": saldo_usado,
        "tiene_saldo_a_favor": tiene_saldo_a_favor,
        "usa_saldo_a_favor": usa_saldo_a_favor,
        "es_pago_mixto": es_pago_mixto,
        "cobros_error": contexto_financiero.get("cobros_error"),
        "ultimo_pago_id": ultimo_pago_id,
        "recibo_url": recibo_url,
    }


def agenda_patient_search(request):
    """Search the full patient registry, independently of appointments."""
    query = request.GET.get("q", "").strip()
    patients = Patient.objects.all().order_by("apellido", "nombre", "pk")
    if not query:
        return JsonResponse({"results": [], "count": 0, "has_next": False})
    for term in query.replace(",", " ").split():
        patients = patients.filter(
            Q(nombre__icontains=term) | Q(apellido__icontains=term)
            | Q(ci__icontains=term) | Q(telefono__icontains=term)
        )
    page = Paginator(patients, 20).get_page(request.GET.get("page"))
    response = JsonResponse({
        "results": [{
            "id": p.pk, "name": str(p), "ci": p.ci,
            "detail_url": reverse("patient_detail", args=[p.pk]),
            "clinical_url": reverse("clinical_records_list", args=[p.pk]),
        } for p in page],
        "count": page.paginator.count,
        "has_next": page.has_next(),
        "page": page.number,
    })
    response["Cache-Control"] = "no-store"
    return response


def _filtro_odontologo(request):
    from .models import Odontologo
    opciones = Odontologo.objects.all()
    seleccionado = request.GET.get("odontologo", "")
    if not seleccionado.isdigit() or not opciones.filter(pk=seleccionado).exists():
        seleccionado = ""
    return {"odontologos": opciones, "odontologo_seleccionado": seleccionado}


def _sincronizar_asistencia_cobros_agrupados(citas, contextos_financieros):
    estados_pendientes = ("pendiente", "confirmado", "En espera")
    pendientes = {
        cita.pk: cita
        for cita in citas
        if cita.estado in estados_pendientes
        and contextos_financieros.get(cita.pk, {}).get("tiene_cobro_agrupado")
        and contextos_financieros[cita.pk]["pago_cita"] > 0
    }
    if not pendientes:
        return

    with transaction.atomic():
        citas_por_actualizar = (
            Appointment.objects.select_for_update()
            .filter(pk__in=pendientes, estado__in=estados_pendientes)
            .order_by("pk")
        )
        for cita in citas_por_actualizar:
            cita.estado = "asistio"
            cita.save(update_fields=["estado"])
            pendientes[cita.pk].estado = cita.estado


def agenda_day(request, day, month, year):
    import calendar
    from activity.live import agenda_revision
    # Capture before reading the agenda: changes made while rendering must be
    # picked up by the next poll rather than acknowledged as already visible.
    live_revision = agenda_revision()

    filtro_profesional = _filtro_odontologo(request)
    profesional = filtro_profesional["odontologo_seleccionado"]
    fecha = date(year, month, day)
    volver_dia_str = request.GET.get("volver_dia", "").strip()
    try:
        volver_dia = datetime.strptime(volver_dia_str, "%Y-%m-%d").date()
    except ValueError:
        volver_dia = None
    print("DEBUG AGENDA_DAY EJECUTADA", fecha)

    dia_bloqueado = DayBlock.objects.filter(
        fecha=fecha
    ).first()

    bloqueos_horarios = {
        bloqueo.hora: bloqueo
        for bloqueo in TimeBlock.objects.filter(fecha=fecha)
    }

    primera_cita_paciente = (
        Appointment.objects
        .filter(paciente_id=OuterRef("paciente_id"))
        .order_by("fecha", "hora", "id")
        .values("id")[:1]
    )

    citas = list(
        Appointment.objects.filter(fecha=fecha)
        .annotate(primera_cita_id=Subquery(primera_cita_paciente))
        .select_related("paciente", "odontologo")
        .prefetch_related("procedimientos", "desglose_tratamientos__odontologo", "desglose_tratamientos__procedimiento")
        .order_by("hora", "id")
    )

    citas_canceladas = [c for c in citas if c.estado == "cancelado"
                        and (not profesional or c.incluye_odontologo(profesional))]
    citas_sin_respuesta = [c for c in citas if c.estado == "sin_respuesta"
                           and (not profesional or c.incluye_odontologo(profesional))]
    citas = [c for c in citas if c.estado not in {"cancelado", "sin_respuesta"}]


    contextos_financieros = _obtener_contexto_financiero_citas(
        citas,
        fecha
    )

    _sincronizar_asistencia_cobros_agrupados(citas, contextos_financieros)

    # Deuda de presupuestos aceptados SIN duplicar pagos de Sonrisar Cobros.
    #
    # El presupuesto representa el valor total del tratamiento, mientras que
    # las citas pueden ir cargando partes de ese mismo tratamiento. Por eso NO
    # debemos sumar deuda de citas + deuda de presupuesto: eso duplica deuda.
    #
    # Para cada paciente calculamos cuánto queda del presupuesto luego de los
    # pagos registrados en Cobros. Más abajo se mostrará el mayor saldo entre
    # citas y presupuesto, evitando contar dos veces el mismo tratamiento.
    patient_ids_dia = {cita.paciente_id for cita in citas if cita.paciente_id}

    total_presupuestos_por_paciente = {
        patient_id: Decimal("0") for patient_id in patient_ids_dia
    }
    total_pagado_presupuesto_local_por_paciente = {
        patient_id: Decimal("0") for patient_id in patient_ids_dia
    }

    presupuestos_confirmados_dia = (
        Budget.objects
        .filter(
            paciente_id__in=patient_ids_dia,
            estado="confirmado",
        )
        .prefetch_related("pagos", "ajustes", "transferencias_enviadas", "transferencias_recibidas")
    )

    for presupuesto in presupuestos_confirmados_dia:
        patient_id = presupuesto.paciente_id
        total_presupuestos_por_paciente[patient_id] = (
            total_presupuestos_por_paciente.get(patient_id, Decimal("0"))
            + _decimal_seguro(presupuesto.total_efectivo)
        )
        total_pagado_presupuesto_local_por_paciente[patient_id] = (
            total_pagado_presupuesto_local_por_paciente.get(patient_id, Decimal("0"))
            + _decimal_seguro(presupuesto.total_pagado)
        )

    resumenes_cobros_dia = obtener_resumen_cobros_pacientes_bulk(
        list(patient_ids_dia)
    ) if patient_ids_dia else {}

    # Deuda TOTAL de citas por paciente, calculada en bloque.
    #
    # Importante para rendimiento: NO llamamos
    # obtener_total_cobrable_paciente_desde_pro() una vez por paciente.
    # Hacemos una sola consulta SQL agrupada y reutilizamos el mismo resumen
    # de Cobros que ya se pidió arriba para todos los pacientes del día.
    totales_cobrables_por_paciente = {
        patient_id: Decimal("0") for patient_id in patient_ids_dia
    }

    if patient_ids_dia:
        totales_cobrables_qs = (
            Appointment.objects
            .filter(paciente_id__in=patient_ids_dia)
            .exclude(estado="cancelado")
            .values("paciente_id")
            .annotate(total_cobrable=Sum("monto_total"))
        )

        for fila in totales_cobrables_qs:
            totales_cobrables_por_paciente[fila["paciente_id"]] = _decimal_seguro(
                fila.get("total_cobrable", 0)
            )

    deuda_citas_por_paciente = {}
    deuda_presupuestos_por_paciente = {}
    saldo_a_favor_por_paciente = {}

    for patient_id in patient_ids_dia:
        total_pagado_cobros = _decimal_seguro(
            resumenes_cobros_dia.get(patient_id, {}).get("total_pagado", 0)
        )

        # Saldo general igual al de Finanzas: pagos netos menos cargos de
        # citas no canceladas. No depende del pago ni del estado de esta cita.
        saldo_a_favor_por_paciente[patient_id] = max(
            total_pagado_cobros
            - totales_cobrables_por_paciente.get(patient_id, Decimal("0")),
            Decimal("0"),
        )

        # Misma lógica usada por Pacientes deudores:
        # total de citas cobrables - total pagado por el paciente.
        deuda_citas = (
            totales_cobrables_por_paciente.get(patient_id, Decimal("0"))
            - total_pagado_cobros
        )
        if deuda_citas < 0:
            deuda_citas = Decimal("0")

        deuda_citas_por_paciente[patient_id] = deuda_citas

        total_presupuestos = total_presupuestos_por_paciente.get(
            patient_id,
            Decimal("0"),
        )
        total_pagado_local = total_pagado_presupuesto_local_por_paciente.get(
            patient_id,
            Decimal("0"),
        )

        # Si un pago está también asentado localmente en el presupuesto, usar el
        # mayor de ambos totales evita descontarlo dos veces.
        total_pagado_reconocido = max(total_pagado_cobros, total_pagado_local + resumenes_cobros_dia.get(patient_id, {}).get("ajuste_transferencias", Decimal("0")))

        deuda_presupuesto = total_presupuestos - total_pagado_reconocido
        if deuda_presupuesto < 0:
            deuda_presupuesto = Decimal("0")

        deuda_presupuestos_por_paciente[patient_id] = deuda_presupuesto

    citas_por_bloque = {}
    for cita in citas:
        citas_por_bloque.setdefault(cita.hora, []).append(cita)

    horarios = []

    extremos = {c.hora for c in citas} | {c.hora_fin for c in citas if c.hora_fin < time(20)}
    for h in sorted(set(horarios_para_fecha(fecha)) | set(citas_por_bloque) | extremos):
        hora_txt = h.strftime("%H:%M")

        if dia_bloqueado and not citas_por_bloque.get(h):
            horarios.append({
                "hora": h,
                "bloqueado": True,
                "motivo": dia_bloqueado.motivo or "Día bloqueado",
                "ocupado_exacto": False,
                "citas_exactas": [],
                "citas_extra": [],
            })
            continue

        bloqueo_horario = bloqueos_horarios.get(h)
        if bloqueo_horario and not citas_por_bloque.get(h):
            horarios.append({
                "hora": h,
                "bloqueado": True,
                "motivo": bloqueo_horario.motivo or "Horario bloqueado",
                "ocupado_exacto": False,
                "citas_exactas": [],
                "citas_extra": [],
            })
            continue

        if en_descanso(fecha, h) and not citas_por_bloque.get(h):
            horarios.append({
                "hora": h,
                "bloqueado": True,
                "motivo": "Descanso",
                "ocupado_exacto": False,
                "citas_exactas": [],
                "citas_extra": [],
            })
            continue

        citas_en_bloque = citas_por_bloque.get(h, [])
        en_curso = [c for c in citas if c.estado != "cancelado"
                    and minutos(c.hora) <= minutos(h) < minutos(c.hora) + c.duracion]
        if en_curso and not citas_en_bloque:
            horarios.append({"hora": h, "bloqueado": True,
                             "motivo": f"Reservado hasta {max(c.hora_fin for c in en_curso):%H:%M}",
                             "ocupado_exacto": True, "citas_exactas": [], "citas_extra": []})
            continue

        if profesional:
            citas_en_bloque = [c for c in citas_en_bloque if c.incluye_odontologo(profesional)]
        if en_curso and not citas_en_bloque:
            horarios.append({"hora": h, "bloqueado": True,
                             "motivo": "Sillón ocupado por otro odontólogo",
                             "ocupado_exacto": True, "citas_exactas": [], "citas_extra": []})
            continue

        citas_exactas = [
            c for c in citas_en_bloque
            if c.hora == h
        ]

        citas_extra = [
            c for c in citas_en_bloque
            if c.hora != h
        ]

        citas_exactas_data = [
            _armar_cita_agenda_rapida(
                cita,
                contextos_financieros
            )
            for cita in citas_exactas
        ]

        citas_extra_data = [
            _armar_cita_agenda_rapida(
                cita,
                contextos_financieros
            )
            for cita in citas_extra
        ]

        # Citas y presupuesto pueden representar el mismo tratamiento.
        # Mostrar el saldo mayor evita duplicar deuda cuando ambos contienen
        # importes del mismo tratamiento.
        for cita_data in citas_exactas_data + citas_extra_data:
            patient_id = cita_data.get("patient_id")
            deuda_citas = deuda_citas_por_paciente.get(
                patient_id,
                Decimal("0"),
            )
            deuda_presupuestos = deuda_presupuestos_por_paciente.get(
                patient_id,
                Decimal("0"),
            )
            deuda_total = max(deuda_citas, deuda_presupuestos)

            cita_data["deuda_citas"] = deuda_citas
            cita_data["deuda_presupuestos"] = deuda_presupuestos
            # IMPORTANTE: "debe" conserva la deuda calculada para el flujo
            # de ESTA cita. No se reemplaza por la deuda global del paciente,
            # porque ese valor se usa para decidir Pendiente / Ya cobrado.
            cita_data["deuda_total_paciente"] = deuda_total
            cita_data["saldo_a_favor_paciente"] = saldo_a_favor_por_paciente.get(
                patient_id, Decimal("0"),
            )

        horarios.append({
            "hora": h,
            "bloqueado": False,
            "motivo": "",
            "ocupado_exacto": len(citas_exactas) > 0 or bool(en_curso),
            "citas_exactas": citas_exactas_data,
            "citas_extra": citas_extra_data,
        })

    deudores = []
    pacientes_ya_agregados = set()

    if not dia_bloqueado:
        for h in horarios:
            if h.get("bloqueado"):
                continue

            for cita in h.get("citas_exactas", []) + h.get("citas_extra", []):
                deuda_total_paciente = _decimal_seguro(
                    cita.get("deuda_total_paciente", 0)
                )
                patient_id = cita.get("patient_id")

                if (
                    deuda_total_paciente > 0
                    and patient_id not in pacientes_ya_agregados
                ):
                    deudores.append(cita)
                    pacientes_ya_agregados.add(patient_id)

    total_deuda_dia = sum(
        (
            _decimal_seguro(d.get("deuda_total_paciente", 0))
            for d in deudores
        ),
        Decimal("0")
    )

    almanaque_mes_str = request.GET.get("almanaque_mes", "").strip()
    try:
        almanaque_base = datetime.strptime(almanaque_mes_str, "%Y-%m-%d").date()
    except ValueError:
        almanaque_base = fecha

    calendario = calendar.Calendar(firstweekday=0)
    semanas_raw = calendario.monthdatescalendar(
        almanaque_base.year,
        almanaque_base.month,
    )
    inicio_mes_visible = semanas_raw[0][0]
    fin_mes_visible = semanas_raw[-1][-1]
    fechas_con_citas = set(
        Appointment.objects
        .filter(fecha__range=[inicio_mes_visible, fin_mes_visible])
        .values_list("fecha", flat=True)
    )
    semanas_almanaque = []
    hoy = fecha_uruguay()
    for semana in semanas_raw:
        semanas_almanaque.append([
            {
                "fecha": dia,
                "numero": dia.day,
                "es_del_mes": dia.month == almanaque_base.month,
                "seleccionado": dia == fecha,
                "es_hoy": dia == hoy,
                "tiene_citas": dia in fechas_con_citas,
            }
            for dia in semana
        ])

    primer_dia_mes = almanaque_base.replace(day=1)
    mes_anterior = (primer_dia_mes - timedelta(days=1)).replace(day=1)
    if almanaque_base.month == 12:
        mes_siguiente = almanaque_base.replace(
            year=almanaque_base.year + 1,
            month=1,
            day=1,
        )
    else:
        mes_siguiente = almanaque_base.replace(
            month=almanaque_base.month + 1,
            day=1,
        )

    nombres_meses = [
        "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Setiembre", "Octubre", "Noviembre", "Diciembre"
    ]

    return render(
        request,
        "core/agenda_day.html",
        {
            **filtro_profesional,
            "agenda_live_revision": live_revision,
            "fecha": fecha,
            "fecha_anterior": fecha - timedelta(days=1),
            "fecha_siguiente": fecha + timedelta(days=1),
            "volver_dia": volver_dia,
            "almanaque_titulo": f"{nombres_meses[almanaque_base.month]} {almanaque_base.year}",
            "almanaque_semanas": semanas_almanaque,
            "mes_anterior": mes_anterior,
            "mes_siguiente": mes_siguiente,
            "horarios": horarios,
            "citas_canceladas": citas_canceladas,
            "citas_sin_respuesta": citas_sin_respuesta,
            "deudores": deudores,
            "total_deuda_dia": total_deuda_dia,
            "dia_bloqueado": dia_bloqueado,
        }
    )

def _absolute_url(request, path_or_url):
    """
    Convierte una ruta relativa (/agenda/...) en URL absoluta.
    Si ya viene absoluta, la devuelve tal cual.
    """
    if not path_or_url:
        return ""

    path_or_url = path_or_url.strip()

    if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
        return path_or_url

    return request.build_absolute_uri(path_or_url)


@login_required
@require_POST
def cobros_agrupado_desde_agenda(request, day, month, year):
    fecha = date(year, month, day)
    agenda_url = reverse("agenda_day", args=[day, month, year])
    seleccion = {}
    try:
        for valor in request.POST.getlist("cita"):
            cita_id, importe = valor.split(":", 1)
            monto = Decimal(importe)
            if not monto.is_finite() or monto <= 0:
                raise ValueError
            seleccion[int(cita_id)] = monto
    except (ValueError, InvalidOperation):
        messages.error(request, "Revisá los importes de las citas seleccionadas.")
        return redirect(agenda_url)

    if not 2 <= len(seleccion) <= 30:
        messages.error(request, "Seleccioná entre 2 y 30 citas para agrupar.")
        return redirect(agenda_url)

    citas = (
        Appointment.objects.select_related("paciente")
        .filter(pk__in=seleccion, fecha=fecha)
        .exclude(estado__in=["cancelado", "no_asistio", "sin_respuesta"])
        .order_by("hora", "pk")
    )
    datos = []
    for cita in citas:
        monto = seleccion[cita.pk]
        if monto > (cita.monto_total or 0) or cita.desglose_tratamientos.filter(importe__isnull=True).exists():
            break
        datos.append({
            "id": cita.pk,
            "patient_id": cita.paciente_id,
            "paciente": f"{cita.paciente.apellido}, {cita.paciente.nombre}".strip(", "),
            "concepto": (", ".join(d.procedimiento.nombre for d in cita.desglose_tratamientos.all()) or cita.motivo or "Servicio odontológico")[:200],
            "monto": str(monto),
            "maximo": str(cita.monto_total),
        })
    if len(datos) != len(seleccion):
        messages.error(request, "Alguna cita cambió. Revisá la agenda y volvé a seleccionarlas.")
        return redirect(agenda_url)

    base = "http://127.0.0.1:8001" if settings.DEBUG else getattr(
        settings, "SONRISAR_COBROS_BASE_URL", "https://sonrisar-cobros-1.onrender.com"
    ).rstrip("/")
    params = urlencode({
        "citas": json.dumps(datos),
        "next": request.build_absolute_uri(agenda_url),
    })
    return redirect(f"{base}/pagos/agrupado/?{params}")


def cobros_nuevo_desde_cita(request, appointment_id):
    cita = get_object_or_404(
        Appointment.objects.select_related("paciente"),
        id=appointment_id
    )

    # En desarrollo local, el botón Cobrar debe abrir Sonrisar Cobros local.
    # En producción, usa la URL configurada para Sonrisar Cobros web.
    if settings.DEBUG:
        cobros_base_url = "http://127.0.0.1:8001"
    else:
        cobros_base_url = getattr(
            settings,
            "SONRISAR_COBROS_BASE_URL",
            "https://sonrisar-cobros-1.onrender.com"
        ).rstrip("/")

    cobros_path = getattr(
        settings,
        "SONRISAR_COBROS_NUEVO_PATH",
        "/pagos/nuevo/"
    )

    paciente_nombre = f"{cita.paciente.apellido}, {cita.paciente.nombre}".strip(", ")

    # Puede venir relativo o absoluto
    next_param = request.GET.get("next", "").strip()
    next_url = _absolute_url(request, next_param) if next_param else ""

    # URL intermedia en Sonrisar Pro:
    # Cobros guarda -> vuelve aquí -> aquí marcamos Asistió -> redirigimos al destino final
    confirmar_pago_url = request.build_absolute_uri(
        reverse("confirmar_pago_desde_cobros")
    )

    confirmar_params = {
        "appointment_id": cita.id,
    }

    if next_url:
        confirmar_params["next"] = next_url

    desglose = list(cita.desglose_tratamientos.select_related("procedimiento", "odontologo"))
    tratamiento_id = request.GET.get("tratamiento", "")
    if desglose and not tratamiento_id and any(d.importe is None for d in desglose):
        messages.warning(request, "Definí los importes de los tratamientos desde Montos antes del cobro general.")
        return redirect(next_param or reverse("agenda_pro"))
    if tratamiento_id and not any(str(d.pk) == tratamiento_id and d.importe is not None and d.importe > 0 for d in desglose):
        messages.error(request, "Seleccioná un tratamiento con importe definido de esta cita.")
        return redirect(next_param or reverse("agenda_pro"))

    from .agenda_links import budget_step
    choice = budget_step(request, cita, confirmar_params)
    if choice is not None:
        return choice

    confirmar_pago_url = f"{confirmar_pago_url}?{urlencode(confirmar_params)}"

    params = {
        "paciente": paciente_nombre,
        "concepto": (", ".join(d.procedimiento.nombre for d in desglose) or cita.motivo or "Consulta odontológica")[:200],
        "appointment_id": cita.id,
        "patient_id": cita.paciente.id,
        "fecha_cita": cita.fecha.strftime("%Y-%m-%d"),
        "next": confirmar_pago_url,
    }

    if tratamiento_id:
        linea = next(d for d in desglose if str(d.pk) == tratamiento_id)
        params["concepto"] = f"{linea.procedimiento.nombre} · {linea.odontologo.nombre}"[:200]
        params["tratamiento_cita_id"] = linea.pk
        resumen = _obtener_pagos_cobros_citas_bulk([cita.pk])
        if resumen is None or cita.pk not in resumen:
            messages.error(request, "No se pudo verificar qué tratamientos están cobrados. Volvé a intentar.")
            return redirect(next_param or reverse("agenda_pro"))
        info = resumen[cita.pk]
        total_neto = max(_decimal_seguro(info.get("total_pagado")), Decimal("0"))
        from .comisiones_geisha import fondos_desglosados
        cobrado = fondos_desglosados(linea, cita, desglose, total_neto, info, [])
        pendiente = max(linea.importe - cobrado, Decimal("0"))
        if pendiente <= 0:
            messages.warning(request, "Este tratamiento ya está cubierto por los pagos registrados.")
            return redirect(next_param or reverse("agenda_pro"))
        # Si hay un abono general cuyo destino es ambiguo, no sugerir un
        # importe: recepción debe elegirlo según el saldo real.
        pagos = info.get("pagos", [])
        if total_neto == 0 or (pagos and all(p.get("tratamiento_cita_id") for p in pagos)
                              and not info.get("devoluciones")):
            params["monto"] = str(pendiente)
        else:
            params["monto"] = ""
            params["aviso_tratamiento"] = "Hay pagos previos en esta cita. Revisá el importe a cobrar."
    elif desglose:
        params["concepto"] = ", ".join(d.procedimiento.nombre for d in desglose)[:200]

    ci = getattr(cita.paciente, "ci", "")
    if ci:
        params["ci"] = ci

    cobros_url = f"{cobros_base_url}{cobros_path}?{urlencode(params)}"
    return redirect(cobros_url)


def confirmar_pago_desde_cobros(request):
    appointment_id = request.GET.get("appointment_id")
    next_url = request.GET.get("next", "").strip()

    if not appointment_id:
        messages.warning(request, "No se recibió la cita a actualizar.")
        return redirect(next_url or reverse("agenda_pro"))

    cita = get_object_or_404(Appointment, id=appointment_id)

    if cita.estado != "cancelado":
        cita.estado = "asistio"

    cita.save()

    cita.refresh_from_db()
    from .agenda_links import link_return
    link_return(request, cita)

    return redirect(next_url or reverse("agenda_pro"))



def cobros_nuevo_desde_paciente(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)

    cobros_base_url = getattr(
        settings,
        "SONRISAR_COBROS_BASE_URL",
        "https://sonrisar-cobros-1.onrender.com"
    ).rstrip("/")

    cobros_path = getattr(
        settings,
        "SONRISAR_COBROS_NUEVO_PATH",
        "/pagos/nuevo/"
    )

    paciente_nombre = f"{paciente.apellido}, {paciente.nombre}".strip(", ")

    next_param = request.GET.get("next", "").strip()
    next_url = _absolute_url(request, next_param) if next_param else ""

    params = {
        "paciente": paciente_nombre,
        "concepto": "Pago odontológico",
        "patient_id": paciente.id,
    }

    ci = getattr(paciente, "ci", "")
    if ci:
        params["ci"] = ci

    if next_url:
        params["next"] = next_url

    cobros_url = f"{cobros_base_url}{cobros_path}?{urlencode(params)}"
    return redirect(cobros_url)


def cobros_nuevo_desde_protesis(request, protesis_id):

    protesis = get_object_or_404(
        Prosthesis.objects.select_related("paciente"),
        id=protesis_id
    )

    cobros_base_url = getattr(
        settings,
        "SONRISAR_COBROS_BASE_URL",
        "http://127.0.0.1:8001"
    ).rstrip("/")

    cobros_path = getattr(
        settings,
        "SONRISAR_COBROS_NUEVO_PATH",
        "/pagos/nuevo/"
    )

    paciente_nombre = (
        f"{protesis.paciente.apellido}, "
        f"{protesis.paciente.nombre}"
    ).strip(", ")

    next_url = request.build_absolute_uri(reverse("protesis_list"))

    params = {
        "paciente": paciente_nombre,
        "concepto": protesis.get_tipo_protesis_display(),
        "patient_id": protesis.paciente.id,
        "protesis_id": protesis.id,
        "next": next_url,
    }

    cobros_url = (
        f"{cobros_base_url}"
        f"{cobros_path}"
        f"?{urlencode(params)}"
    )

    return redirect(cobros_url)



def obtener_pagos_cobros_paciente(request, paciente):
    cobros_base_url = getattr(
        settings,
        "SONRISAR_COBROS_BASE_URL",
        "https://sonrisar-cobros-1.onrender.com"
    ).rstrip("/")

    cobros_api_path = getattr(
        settings,
        "SONRISAR_COBROS_API_PACIENTE_PATH",
        "/pagos/api/por-paciente/"
    )

    paciente_nombre = f"{paciente.apellido}, {paciente.nombre}".strip(", ")

    api_url = f"{cobros_base_url}{cobros_api_path}?{urlencode({'paciente': paciente_nombre})}"

    try:
        with urlopen(api_url, timeout=6) as response:
            data = json.loads(response.read().decode("utf-8"))

        if data.get("ok"):
            return data.get("pagos", []), None

        return [], data.get("error", "No se pudieron obtener los pagos.")

    except (URLError, HTTPError, TimeoutError, ValueError, json.JSONDecodeError):
        return [], "No fue posible conectar con Sonrisar Cobros."
        

def obtener_pago_cobros_cita(
    appointment_id,
    patient_id=None
):

    cobros_base_url = getattr(
        settings,
        "SONRISAR_COBROS_BASE_URL",
        "https://sonrisar-cobros-1.onrender.com"
    ).rstrip("/")

    cobros_api_path = getattr(
        settings,
        "SONRISAR_COBROS_API_CITA_PATH",
        "/pagos/api/por-cita/"
    )

    params = {
        "appointment_id": appointment_id,
    }

    # =====================================
    # NUEVO
    # =====================================
    if patient_id:
        params["patient_id"] = patient_id

    api_url = (
        f"{cobros_base_url}"
        f"{cobros_api_path}"
        f"?{urlencode(params)}"
    )

    try:

        with urlopen(api_url, timeout=6) as response:

            data = json.loads(
                response.read().decode("utf-8")
            )

        total_pagado = Decimal(
            str(data.get("total_pagado", 0))
        )

        if data.get("ok"):

            return {
                "tiene_pago": total_pagado > 0,
                "total_pagado": str(total_pagado),
                "tipo_pago": data.get(
                    "tipo_pago",
                    "pagado"
                ),
                "pagos": data.get(
                    "pagos",
                    []
                ),
                "error": None,
            }

        return {
            "tiene_pago": False,
            "total_pagado": "0",
            "tipo_pago": "pagado",
            "pagos": [],
            "error": data.get(
                "error",
                "No se pudo obtener el pago."
            ),
        }

    except (
        URLError,
        HTTPError,
        TimeoutError,
        ValueError,
        json.JSONDecodeError
    ):

        return {
            "tiene_pago": False,
            "total_pagado": "0",
            "tipo_pago": "pagado",
            "pagos": [],
            "error": (
                "No fue posible conectar "
                "con Sonrisar Cobros."
            ),
        }

def obtener_pacientes_con_pago(request, pacientes):
    """
    Devuelve un set con ids de pacientes que tienen al menos un pago
    registrado en Sonrisar Cobros.
    """
    pacientes_pagados = set()

    for paciente in pacientes:
        pagos, error = obtener_pagos_cobros_paciente(request, paciente)
        if pagos and not error:
            pacientes_pagados.add(paciente.id)

    return pacientes_pagados



def agenda_week(request):
    hoy = fecha_uruguay()
    inicio_semana = hoy - timedelta(days=hoy.weekday())  # lunes
    fin_semana = inicio_semana + timedelta(days=6)

    selected_day = request.GET.get("day")  # 1=lunes ... 7=domingo

    # Citas de la semana (optimizado)
    citas_qs = (
        Appointment.objects.filter(fecha__range=[inicio_semana, fin_semana])
        .select_related("paciente")
        .order_by("fecha", "hora")
    )

    if selected_day:
        citas_qs = citas_qs.filter(fecha__iso_week_day=int(selected_day))

    # Lista de días a mostrar (si filtra, mostramos solo ese día)
    if selected_day:
        dias = [inicio_semana + timedelta(days=int(selected_day) - 1)]
    else:
        dias = [inicio_semana + timedelta(days=i) for i in range(7)]

    # Armamos la grilla: por cada día, todos los horarios + ocupado/libre
    week_grid = []
    horarios_base = generar_horarios()  # 09:00 a 19:30 cada 30 min

    for dia in dias:
        citas_del_dia = [c for c in citas_qs if c.fecha == dia]
        citas_por_hora = {c.hora: c for c in citas_del_dia}

        slots = []
        for h in horarios_base:
            cita = citas_por_hora.get(h)
            if cita:
                slots.append({
                    "hora": h,
                    "ocupado": True,
                    "id": cita.id,
                    "paciente": f"{cita.paciente.apellido}, {cita.paciente.nombre}",
                    "motivo": cita.motivo,
                    "estado": cita.estado,
                })
            else:
                slots.append({
                    "hora": h,
                    "ocupado": False,
                })

        week_grid.append({
            "fecha": dia,
            "slots": slots
        })

    contexto = {
        "week_grid": week_grid,
        "inicio": inicio_semana,
        "fin": fin_semana,
        "selected_day": selected_day,
    }

    return render(request, "core/agenda_week.html", contexto)


def agenda_month(request):
    hoy = fecha_uruguay()
    primer_dia = hoy.replace(day=1)

    if hoy.month == 12:
        ultimo_dia = date(hoy.year, 12, 31)
    else:
        ultimo_dia = date(hoy.year, hoy.month + 1, 1) - timedelta(days=1)

    citas = Appointment.objects.filter(
        fecha__range=[primer_dia, ultimo_dia]
    ).order_by("fecha", "hora")

    # 🔥 FORMATO LISTO, SIMPLE, SIN FILTROS DJANGO
    meses = {
        1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
        5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
        9: "setiembre", 10: "octubre", 11: "noviembre", 12: "diciembre"
    }

    primer_texto = f"{primer_dia.day} de {meses[primer_dia.month]} de {primer_dia.year}"
    ultimo_texto = f"{ultimo_dia.day} de {meses[ultimo_dia.month]} de {ultimo_dia.year}"

    contexto = {
        "primer_texto": primer_texto,
        "ultimo_texto": ultimo_texto,
        "citas": citas,
    }

    return render(request, "core/agenda_month.html", contexto)


# VISTA DEL CALENDARIO MENSUAL
def agenda_mensual_calendario(request):
    hoy = fecha_uruguay()
    year = int(request.GET.get("year", hoy.year))
    month = int(request.GET.get("month", hoy.month))

    q = request.GET.get("q", "").strip()
    resultados = None

    if q:
        resultados = Appointment.objects.filter(
            Q(paciente__nombre__icontains=q) |
            Q(paciente__apellido__icontains=q) |
            Q(paciente__ci__icontains=q) |
            Q(motivo__icontains=q)
        ).select_related("paciente").order_by("fecha", "hora")

    cal = calendar.Calendar(firstweekday=0)
    semanas = cal.monthdayscalendar(year, month)

    citas = (
        Appointment.objects.filter(
            fecha__year=year,
            fecha__month=month
        )
        .select_related("paciente")
        .order_by("fecha", "hora")
    )

    citas_por_dia = {}
    for cita in citas:
        dia = cita.fecha.day
        citas_por_dia.setdefault(dia, []).append(cita)

    bloqueos_mes = DayBlock.objects.filter(
        fecha__year=year,
        fecha__month=month
    )

    bloqueos_por_dia = {
        bloqueo.fecha.day: bloqueo
        for bloqueo in bloqueos_mes
    }

    horarios_base = generar_horarios()
    slots_por_dia = {}

    dias_en_grilla = set()
    for semana in semanas:
        for d in semana:
            if d != 0:
                dias_en_grilla.add(d)

    for d in dias_en_grilla:
        dia_bloqueado = bloqueos_por_dia.get(d)
        citas_del_dia = citas_por_dia.get(d, [])
        citas_por_bloque = agrupar_citas_por_bloque(citas_del_dia)

        slots = []

        for h in horarios_base:
            hora_txt = h.strftime("%H:%M")

            if dia_bloqueado:
                slots.append({
                    "hora": h,
                    "ocupado": False,
                    "bloqueado": True,
                    "motivo_bloqueo": dia_bloqueado.motivo or "Día bloqueado",
                    "citas": [],
                })
                continue

            if en_descanso(date(year, month, d), h):
                slots.append({
                    "hora": h,
                    "ocupado": False,
                    "bloqueado": True,
                    "motivo_bloqueo": "Descanso",
                    "citas": [],
                })
                continue

            citas_en_bloque = citas_por_bloque.get(h, [])

            if citas_en_bloque:
                slots.append({
                    "hora": h,
                    "ocupado": True,
                    "bloqueado": False,
                    "citas": [
                        {
                            "id": c.id,
                            "patient_id": c.paciente.id,
                            "hora_real": c.hora,
                            "paciente": f"{c.paciente.apellido}, {c.paciente.nombre}",
                            "motivo": c.motivo,
                            "estado": c.estado,
                        }
                        for c in citas_en_bloque
                    ],
                })
            else:
                slots.append({
                    "hora": h,
                    "ocupado": False,
                    "bloqueado": False,
                    "citas": [],
                })

        slots_por_dia[d] = slots

    slots_por_dia_str = {str(k): v for k, v in slots_por_dia.items()}

    prev_month = month - 1
    prev_year = year
    if prev_month == 0:
        prev_month = 12
        prev_year -= 1

    next_month = month + 1
    next_year = year
    if next_month == 13:
        next_month = 1
        next_year += 1

    MESES = [
        "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Setiembre", "Octubre", "Noviembre", "Diciembre"
    ]

    return render(
        request,
        "core/agenda_mensual_calendario.html",
        {
            "hoy": hoy,
            "year": year,
            "month": month,
            "nombre_mes": MESES[month],
            "semanas": semanas,
            "citas_por_dia": citas_por_dia,
            "slots_por_dia": slots_por_dia,
            "slots_por_dia_str": slots_por_dia_str,
            "bloqueos_por_dia": bloqueos_por_dia,
            "prev_month": prev_month,
            "prev_year": prev_year,
            "next_month": next_month,
            "next_year": next_year,
            "q": q,
            "resultados": resultados,
        }
    )

# ENDPOINT JSON PARA FULLCALENDAR

def agenda_citas_json(request):
    citas = Appointment.objects.select_related("paciente")

    eventos = []
    for cita in citas:
        eventos.append({
            "id": cita.id,
            "title": f"{cita.paciente}",   # nombre del paciente
            "start": f"{cita.fecha}T{cita.hora}",
            "url": reverse("appointment_edit", args=[cita.id]),
            "extendedProps": {
                "estado": cita.estado,
                "motivo": cita.motivo,    # ← AGREGADO
            }
        })

    return JsonResponse(eventos, safe=False)


# 📅 AGENDA SEMANAL (CALENDARIO)
def agenda_semanal_calendario(request):
    return render(request, "core/agenda_semanal_calendario.html")


def patient_delete(request, id):
    paciente = get_object_or_404(Patient, id=id)

    if request.method == "POST":
        paciente.delete()
        return redirect(_patients_return_url(request.GET.get("next")) or "patient_list")

    return render(request, "core/patient_confirm_delete.html", {
        "paciente": paciente
    })


# =============================
# 📅 AGENDA (alias seguro)
# =============================
def agenda(request):
    return redirect("citas_list")


# =============================
# 📲 WHATSAPP (recordatorios)
# =============================

def _mensaje_recordatorio(cita, tipo_recordatorio="24h"):
    paciente = cita.paciente
    nombre = paciente.nombre

    dias = {
        0: "Lunes",
        1: "Martes",
        2: "Miércoles",
        3: "Jueves",
        4: "Viernes",
        5: "Sábado",
        6: "Domingo",
    }

    fecha_txt = f"{dias[cita.fecha.weekday()]} {cita.fecha.strftime('%d/%m/%Y')}"
    hora_txt = cita.hora.strftime("%H:%M")

    if tipo_recordatorio == "72h":
        return (
            f"Hola {nombre} 😊\n\n"
            f"Te recordamos tu cita odontológica el *{fecha_txt}* "
            f"a las *{hora_txt}* en *Sonrisar – Centro Odontológico*.\n\n"
            f"📍 Román Guerra 752, Maldonado\n\n"
            f"Agradecemos que *CONFIRMES* tu asistencia por este medio.\n\n"
            f"📌 24 horas antes te enviaremos un nuevo recordatorio.\n\n"
            f"¡Muchas gracias! 🦷✨\n\n"
            f"https://maps.google.com/?q=Roman+Guerra+752+Maldonado+Uruguay"
        )

    return (
        f"Hola {nombre} 😊\n\n"
        f"Te recordamos tu cita odontológica para mañana *{fecha_txt}* "
        f"a las *{hora_txt}* en *Sonrisar – Centro Odontológico*.\n\n"
        f"Para mantener tu reserva, necesitamos que vuelvas a *CONFIRMAR* tu asistencia.\n\n"
        f"¡Te esperamos! 🦷✨\n\n"
    )

    

def iniciar_recordatorios_manana(request):
    fecha_objetivo = date.today() + timedelta(days=1)

    citas = (
        Appointment.objects
        .filter(fecha=fecha_objetivo)
        .exclude(estado="cancelado")
        .select_related("paciente")
        .order_by("hora")
    )

    if not citas.exists():
        messages.warning(request, "No hay citas para mañana.")
        return redirect("whatsapp_reminders")

    request.session["recordatorios_lista"] = [c.id for c in citas]
    request.session["tipo_recordatorio"] = "24h"

    return redirect("siguiente_recordatorio")


def iniciar_recordatorios_72h(request):
    fecha_objetivo = date.today() + timedelta(days=3)

    citas = (
        Appointment.objects
        .filter(fecha=fecha_objetivo)
        .exclude(estado="cancelado")
        .select_related("paciente")
        .order_by("hora")
    )

    if not citas.exists():
        messages.warning(request, "No hay citas para dentro de 72 horas.")
        return redirect("whatsapp_reminders")

    request.session["recordatorios_lista"] = [c.id for c in citas]
    request.session["tipo_recordatorio"] = "72h"

    return redirect("siguiente_recordatorio")


def siguiente_recordatorio(request):
    lista = request.session.get("recordatorios_lista", [])

    if not lista:
        request.session.pop("tipo_recordatorio", None)
        messages.success(request, "Todos los recordatorios fueron enviados correctamente.")
        return redirect("whatsapp_reminders")

    cita_id = lista[0]  # No se borra hasta confirmar envío
    cita = get_object_or_404(
        Appointment.objects.select_related("paciente"),
        id=cita_id
    )

    paciente = cita.paciente
    telefono_num = normalizar_telefono_whatsapp(paciente.telefono)

    if not telefono_num:
        messages.warning(request, f"El paciente {paciente} no tiene un teléfono válido para WhatsApp. Revisá el número y el prefijo internacional (+ o 00). Se salta.")
        lista.pop(0)
        request.session["recordatorios_lista"] = lista
        return redirect("siguiente_recordatorio")

    tipo_recordatorio = request.session.get("tipo_recordatorio", "24h")
    mensaje = _mensaje_recordatorio(cita, tipo_recordatorio)

    params = urlencode({"text": mensaje})
    url_whatsapp = f"https://web.whatsapp.com/send?phone={telefono_num}&{params}"

    return render(request, "core/esperando.html", {
        "url_whatsapp": url_whatsapp,
        "cita": cita,
        "tipo_recordatorio": tipo_recordatorio,
    })


def confirmar_envio(request):
    lista = request.session.get("recordatorios_lista", [])

    if lista:
        lista.pop(0)
        request.session["recordatorios_lista"] = lista

    if not lista:
        request.session.pop("tipo_recordatorio", None)
        messages.success(request, "Todos los recordatorios fueron enviados.")
        return redirect("whatsapp_reminders")

    return redirect("siguiente_recordatorio")


def cita_recordatorio(request, id):
    cita = get_object_or_404(
        Appointment.objects.select_related("paciente"),
        id=id
    )

    tipo = request.GET.get("tipo", "24h")
    if tipo not in ["24h", "72h"]:
        tipo = "24h"

    paciente = cita.paciente
    telefono_num = normalizar_telefono_whatsapp(paciente.telefono)

    if not telefono_num:
        messages.warning(request, "Este paciente no tiene un teléfono válido para WhatsApp. Revisá el número y el prefijo internacional (+ o 00).")
        return redirect("whatsapp_reminders")

    mensaje = _mensaje_recordatorio(cita, tipo)
    params = urlencode({"text": mensaje})
    url_whatsapp = f"https://web.whatsapp.com/send?phone={telefono_num}&{params}"

    return redirect(url_whatsapp)


def whatsapp_reminders(request):
    tipo = request.GET.get("tipo", "24h")

    if tipo == "72h":
        fecha_objetivo = date.today() + timedelta(days=3)
        titulo_fecha = "Recordatorios 72 h"
    else:
        tipo = "24h"
        fecha_objetivo = date.today() + timedelta(days=1)
        titulo_fecha = "Recordatorios 24 h"

    citas = (
        Appointment.objects
        .filter(fecha=fecha_objetivo)
        .exclude(estado="cancelado")
        .select_related("paciente")
        .order_by("hora")
    )

    return render(
        request,
        "core/whatsapp_reminders.html",
        {
            "citas": citas,
            "fecha_objetivo": fecha_objetivo,
            "tipo": tipo,
            "titulo_fecha": titulo_fecha,
        }
    )


def whatsapp_paciente(request, id):
    cita = get_object_or_404(
        Appointment.objects.select_related("paciente"),
        id=id
    )

    paciente = cita.paciente
    telefono_num = normalizar_telefono_whatsapp(paciente.telefono)

    if not telefono_num:
        messages.warning(request, "Este paciente no tiene un teléfono válido para WhatsApp. Revisá el número y el prefijo internacional (+ o 00).")
        return redirect("whatsapp_reminders")

    mensaje = _mensaje_recordatorio(cita, "24h")
    params = urlencode({"text": mensaje})
    url_whatsapp = f"https://web.whatsapp.com/send?phone={telefono_num}&{params}"

    return redirect(url_whatsapp)


# =========================
# RAYOS X
# =========================

def rayos_x_list(request, paciente_id):
    paciente = get_object_or_404(Patient, id=paciente_id)
    rayos = RayosX.objects.filter(paciente=paciente).order_by("-fecha")

    return render(
        request,
        "core/rayos_x_list.html",
        {
            "paciente": paciente,
            "rayos": rayos,
        }
    )


def rayos_x_new(request, paciente_id):
    paciente = get_object_or_404(Patient, id=paciente_id)
    next_url = request.GET.get("next") or request.POST.get("next") or ""

    if request.method == "POST":
        form = RayosXForm(request.POST, request.FILES)
        if form.is_valid():
            rx = form.save(commit=False)
            rx.paciente = paciente
            rx.save()
            url_lista = reverse("rayos_x_list", args=[paciente.id])
            if next_url:
                url_lista += "?" + urlencode({"next": next_url})
            return redirect(url_lista)
    else:
        form = RayosXForm()

    return render(
        request,
        "core/rayos_x_form.html",
        {
            "form": form,
            "paciente": paciente,
            "next_url": next_url,
        }
    )


def rayos_x_detail(request, rx_id):
    rx = get_object_or_404(RayosX, id=rx_id)

    return render(
        request,
        "core/rayos_x_detail.html",
        {
            "rx": rx,
        }
    )


def rayos_x_delete(request, rx_id):
    rx = get_object_or_404(RayosX, id=rx_id)
    paciente_id = rx.paciente.id

    if request.method == "POST":
        rx.delete()
        return redirect("rayos_x_list", paciente_id=paciente_id)

    return render(
        request,
        "core/rayos_x_confirm_delete.html",
        {
            "rx": rx,
        }
    )

# ============================
# LISTA DE TODAS LAS CITAS
# ============================
def lista_de_citas(request):
    citas = Appointment.objects.select_related("paciente").order_by("fecha", "hora")
    return render(request, "core/appointments_list.html", {"citas": citas})


# =============================
# INVENTARIO
# =============================


def inventory_list(request):
    query = request.GET.get("q", "")
    faltantes = request.GET.get("faltantes", "")

    productos = Inventory.objects.all().order_by("nombre")

    if query:
        productos = productos.filter(
            Q(nombre__icontains=query) |
            Q(codigo__icontains=query) |
            Q(categoria__icontains=query) |
            Q(proveedor__icontains=query)
        )

    if faltantes == "1":
        productos = productos.filter(stock__lte=F("stock_minimo"))

    total_productos = Inventory.objects.count()
    sin_stock = Inventory.objects.filter(stock=0).count()
    bajo_stock = Inventory.objects.filter(
        stock__gt=0,
        stock__lte=F("stock_minimo")
    ).count()
    total_faltantes = Inventory.objects.filter(
        stock__lte=F("stock_minimo")
    ).count()

    valor_total = sum(
        (p.stock or 0) * (p.precio or 0)
        for p in Inventory.objects.all()
    )

    paginator = Paginator(productos, 20)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(
        request,
        "core/inventory_list.html",
        {
            "productos": page_obj,
            "query": query,
            "page_obj": page_obj,
            "faltantes": faltantes,
            "total_faltantes": total_faltantes,
            "total_productos": total_productos,
            "sin_stock": sin_stock,
            "bajo_stock": bajo_stock,
            "valor_total": valor_total,
        }
    )


def inventory_new(request):
    if request.method == "POST":
        form = InventoryForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("inventory_list")
    else:
        form = InventoryForm()

    return render(request, "core/inventory_form.html", {
        "form": form,
        "modo": "nuevo",
        "producto": None
    })


def inventory_edit(request, pk):
    producto = get_object_or_404(Inventory, pk=pk)
    next_url = request.GET.get("next") or request.POST.get("next")

    if request.method == "POST":
        form = InventoryForm(request.POST, instance=producto)
        if form.is_valid():
            form.save()
            if next_url:
                return redirect(next_url)
            return redirect("inventory_list")
    else:
        form = InventoryForm(instance=producto)

    return render(request, "core/inventory_edit.html", {
        "form": form,
        "producto": producto,
        "next": next_url,
    })


def inventory_delete(request, pk):
    producto = get_object_or_404(Inventory, pk=pk)

    # Si querés confirmación, podés hacer un template confirm.
    # Para hacerlo simple: borra directo por GET (funciona)
    producto.delete()
    return redirect("inventory_list")
    


def agenda_calendar_month(request):
    hoy = fecha_uruguay()
    year = hoy.year
    month = hoy.month

    primer_dia = date(year, month, 1)
    ultimo_dia = date(year, month, monthrange(year, month)[1])

    turnos = (
        Appointment.objects
        .filter(fecha__range=(primer_dia, ultimo_dia))
        .select_related()  # 🔒 SIN nombre → no rompe nada
        .order_by("fecha", "hora")
    )

    context = {
        "year": year,
        "month": month,
        "turnos": turnos,
    }

    return render(request, "core/agenda_month.html", context)



def agenda_calendario(request):
    today = fecha_uruguay()

    month = int(request.GET.get("month", today.month))
    year = int(request.GET.get("year", today.year))

    # ============================
    # 🔍 BUSCADOR DE CITAS
    # ============================
    q = request.GET.get("q", "").strip()
    resultados = None

    if q:
        resultados = Appointment.objects.filter(
            Q(paciente__nombre__icontains=q) |
            Q(paciente__apellido__icontains=q) |
            Q(paciente__ci__icontains=q) |
            Q(motivo__icontains=q)
        ).select_related("paciente").order_by("fecha", "hora")

    # ============================
    # 📅 GENERAR CALENDARIO
    # ============================
    cal = calendar.Calendar(firstweekday=0)
    semanas = cal.monthdayscalendar(year, month)

    # Cargar citas del mes
    citas = Appointment.objects.filter(
        fecha__year=year,
        fecha__month=month
    ).select_related("paciente")

    citas_por_dia = {}
    for c in citas:
        d = c.fecha.day
        citas_por_dia.setdefault(d, []).append(c)

    # Meses en español
    meses = {
        1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
        5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
        9: "setiembre", 10: "octubre", 11: "noviembre", 12: "diciembre"
    }

    # Navegación entre meses
    prev_month = month - 1 if month > 1 else 12
    prev_year  = year - 1 if month == 1 else year

    next_month = month + 1 if month < 12 else 1
    next_year  = year + 1 if month == 12 else year

    return render(
        request,
        "core/agenda_mensual_calendario.html",
        {
            "month": month,
            "year": year,
            "semanas": semanas,
            "citas_por_dia": citas_por_dia,
            "nombre_mes": meses[month],

            # Navegación
            "prev_month": prev_month,
            "prev_year": prev_year,
            "next_month": next_month,
            "next_year": next_year,

            # 🔥 VARIABLES DEL BUSCADOR (esto antes NO estaba)
            "q": q,
            "resultados": resultados,
        }
    )


def agenda_horarios_dia(request, year, month, day):
    fecha = date(year, month, day)

    # Horario del consultorio: 09:00 a 19:00 cada 30 minutos
    inicio = datetime.combine(fecha, time(9, 0))
    fin = datetime.combine(fecha, time(19, 0))

    horarios = []
    actual = inicio
    while actual < fin:
        horarios.append(actual.time())
        actual += timedelta(minutes=30)

    ocupados = Appointment.objects.filter(
        fecha=fecha
    ).values_list("hora", flat=True)

    return render(request, "core/agenda_horarios_dia.html", {
        "fecha": fecha,
        "horarios": horarios,
        "ocupados": ocupados,
        "descansos": [h for h in horarios if en_descanso(fecha, h)],
    })


def agenda_hoy(request):
    hoy = fecha_uruguay()
    return redirect(
        "agenda_day",
        day=hoy.day,
        month=hoy.month,
        year=hoy.year
    )

from django.http import HttpResponse
from core.utils.wati import enviar_whatsapp

def test_whatsapp(request):
    numero = "59892706293"   # sin signo +
    mensaje = "Hola! Este es un mensaje de prueba desde SonrisAR Pro ✔️"
    
    status, result = enviar_whatsapp(numero, mensaje)
    return HttpResponse(f"STATUS: {status}<br>RESPUESTA: {result}")


from django.db.models import Count
from datetime import date

def dashboard_asistencia(request):
    today = date.today()
    month = int(request.GET.get("month", today.month))
    year = int(request.GET.get("year", today.year))

    citas = Appointment.objects.filter(
        fecha__year=year,
        fecha__month=month
    )

    total = citas.count()
    asistieron = citas.filter(estado="asistio").count()
    no_asistieron = citas.filter(estado="no_asistio").count()
    confirmados = citas.filter(estado="confirmado").count()
    cancelados = citas.filter(estado="cancelado").count()
    pendientes = citas.filter(estado="pendiente").count()

    porcentaje = 0
    if total > 0:
        porcentaje = round((asistieron / total) * 100, 1)

    # 🔥 RANKING PACIENTES QUE MÁS FALTAN
    ranking = (
        citas.filter(estado="no_asistio")
        .values("paciente__apellido", "paciente__nombre")
        .annotate(faltas=Count("id"))
        .order_by("-faltas")
    )

    context = {
        "month": month,
        "year": year,
        "total": total,
        "asistieron": asistieron,
        "no_asistieron": no_asistieron,
        "confirmados": confirmados,
        "cancelados": cancelados,
        "pendientes": pendientes,
        "porcentaje": porcentaje,
        "ranking": ranking,
    }

    return render(request, "core/dashboard_asistencia.html", context)


from django.http import HttpResponse

def service_worker(request):
    js = """
const CACHE_NAME = "sonrisar-static-v3";

const urlsToCache = [
  "/static/manifest.json"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(urlsToCache);
    })
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key !== CACHE_NAME).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET" || !new URL(event.request.url).pathname.startsWith("/static/")) return;
  event.respondWith(
    fetch(event.request).catch(() => caches.match(event.request))
  );
});
"""
    return HttpResponse(js, content_type="application/javascript")


# ===================================
# CALENDARIO PRO SONRISAR
# ===================================
def color_cita_por_motivo(motivo):
    if not motivo:
        return "#6b7280"  # gris

    m = motivo.lower()

    if m == "carilla":
        return "#9b365d"

    if m == "t.p.i":
        return "#435b18"

    if "consulta" in m or "diagnóstico" in m or "diagnostico" in m or "valoración" in m or "valoracion" in m:
        return "#6b7280"  # gris

    if "limpieza" in m:
        return "#1f9bd1"  # celeste

    if "resina" in m:
        return "#ffd400"  # amarillo

    if "ajuste" in m and "ortodoncia" in m:
        return "#1aa7a1"  # turquesa

    if "segunda colocación" in m or "segunda colocacion" in m:
        return "#2e7d32"  # verde fuerte

    if "provisorio" in m:
        return "#e67e22"  # naranja

    if "contenciones" in m or "contención" in m or "contencion" in m:
        return "#287c8e"  # azul petróleo

    if "placa nmr" in m:
        return "#8e6bbe"  # violeta suave

    if "control" in m:
        return "#607d8b"  # gris azulado

    if "corona" in m:
        return "#a66a00"  # dorado oscuro

    if "puente fijo" in m:
        return "#4f46e5"  # índigo

    if "colocación nueva" in m or "colocacion nueva" in m:
        return "#2563eb"  # azul

    if "retiro" in m and "bracket" in m:
        return "#795548"  # marrón

    if "ajuste" in m and "limpieza" in m:
        return "#00bfa5"  # verde agua

    if "endodoncia" in m:
        return "#8e24aa"  # lila

    if "extracción" in m or "extraccion" in m:
        return "#d32f2f"  # rojo

    if "prótesis" in m or "protesis" in m:
        return "#e91e63"  # rosado

    if "urgencia" in m:
        return "#ff8c00"  # naranja

    if "despegados" in m:
        return "#ff6b6b"  # rojo suave

    if "blanqueamiento" in m:
        return "#c8b6e2"  # lila pastel medio

    return "#26ABA5"


def agenda_pro(request):
    import calendar

    hoy = fecha_uruguay()

    fecha_str = request.GET.get("fecha")
    q = request.GET.get("q", "").strip()

    if fecha_str:
        try:
            fecha_base = datetime.strptime(fecha_str, "%Y-%m-%d").date()
        except ValueError:
            fecha_base = hoy
    else:
        fecha_base = hoy

    inicio_semana = fecha_base - timedelta(days=fecha_base.weekday())
    fin_semana = inicio_semana + timedelta(days=5)

    dias = [inicio_semana + timedelta(days=i) for i in range(6)]
    horarios = sorted({h for dia in dias for h in horarios_para_fecha(dia)})

    bloqueos_semana = DayBlock.objects.filter(fecha__range=[inicio_semana, fin_semana])

    bloqueos_por_dia = {bloqueo.fecha: bloqueo for bloqueo in bloqueos_semana}
    bloqueos_por_dia_str = {bloqueo.fecha.strftime("%Y-%m-%d"): bloqueo for bloqueo in bloqueos_semana}

    bloqueos_horarios_semana = TimeBlock.objects.filter(
        fecha__range=[inicio_semana, fin_semana]
    )
    bloqueos_horarios = {
        (bloqueo.fecha, bloqueo.hora): bloqueo
        for bloqueo in bloqueos_horarios_semana
    }

    primera_cita_paciente = (
        Appointment.objects
        .filter(paciente_id=OuterRef("paciente_id"))
        .order_by("fecha", "hora", "id")
        .values("id")[:1]
    )

    citas_semana = (
        Appointment.objects
        .filter(fecha__range=[inicio_semana, fin_semana])
        .exclude(estado__in=["cancelado", "sin_respuesta"])
        .annotate(primera_cita_id=Subquery(primera_cita_paciente))
        .select_related("paciente", "odontologo")
        .prefetch_related("procedimientos", "desglose_tratamientos__odontologo", "desglose_tratamientos__procedimiento")
        .order_by("fecha", "hora")
    )

    todas_citas_reservadas = list(citas_semana)
    profesional = _filtro_odontologo(request)["odontologo_seleccionado"]
    if profesional:
        citas_semana = citas_semana.filter(
            Q(desglose_tratamientos__odontologo_id=profesional) |
            Q(desglose_tratamientos__isnull=True, odontologo_id=profesional)).distinct()

    if q:
        filtro = Q()
        for palabra in q.split():
            filtro &= (
                Q(paciente__nombre__icontains=palabra) |
                Q(paciente__apellido__icontains=palabra) |
                Q(paciente__ci__icontains=palabra)
            )
        citas_semana = citas_semana.filter(filtro)

    citas_por_dia = {dia: {} for dia in dias}

    for cita in citas_semana:
        bloque = cita.hora
        citas_por_dia.setdefault(cita.fecha, {}).setdefault(bloque, []).append(cita)

    for dia in citas_por_dia:
        for bloque in citas_por_dia[dia]:
            citas_por_dia[dia][bloque].sort(key=lambda c: c.hora)

    horarios = sorted(set(horarios) | {h for bloques in citas_por_dia.values() for h in bloques})
    extremos = {c.hora for c in todas_citas_reservadas}
    extremos |= {c.hora_fin for c in todas_citas_reservadas if c.hora_fin < time(20)}
    horarios = sorted(set(horarios) | extremos)
    filas = []

    for hora in horarios:
        celdas = []

        for dia in dias:
            dia_bloqueado = bloqueos_por_dia.get(dia)
            citas_en_bloque = citas_por_dia.get(dia, {}).get(hora, [])

            finales_del_dia = {c.hora_fin for c in todas_citas_reservadas
                               if c.fecha == dia and c.estado != "cancelado"}
            if not citas_en_bloque and hora not in horarios_para_fecha(dia) and hora not in finales_del_dia:
                celdas.append({"ocupado": False, "bloqueado": True,
                               "tipo_bloqueo": "fuera", "motivo_bloqueo": "Fuera de horario",
                               "citas": [], "fecha": dia, "hora": hora})
                continue

            if not citas_en_bloque and en_descanso(dia, hora):
                celdas.append({"ocupado": False, "bloqueado": True,
                               "tipo_bloqueo": "descanso", "motivo_bloqueo": "Descanso",
                               "citas": [], "fecha": dia, "hora": hora})
                continue

            if dia_bloqueado and not citas_en_bloque:
                celdas.append({
                    "ocupado": False,
                    "bloqueado": True,
                    "tipo_bloqueo": "dia",
                    "motivo_bloqueo": dia_bloqueado.motivo or "Día bloqueado",
                    "citas": [],
                    "fecha": dia,
                    "hora": hora,
                })
                continue

            bloqueo_horario = bloqueos_horarios.get((dia, hora))
            if bloqueo_horario and not citas_en_bloque:
                celdas.append({
                    "ocupado": False,
                    "bloqueado": True,
                    "tipo_bloqueo": "horario",
                    "motivo_bloqueo": bloqueo_horario.motivo or "Horario bloqueado",
                    "citas": [],
                    "fecha": dia,
                    "hora": hora,
                })
                continue

            if citas_en_bloque:
                citas_preparadas = []

                for cita in citas_en_bloque:
                    estado_texto = cita.get_estado_display()

                    if estado_texto == "En espera":
                        estado_color = "#c8b6e2"
                    elif cita.estado == "pendiente":
                        estado_color = "#ffc107"
                    elif cita.estado == "confirmado":
                        estado_color = "#0d6efd"
                    elif cita.estado == "asistio":
                        estado_color = "#198754"
                    elif cita.estado == "no_asistio":
                        estado_color = "#dc3545"
                    elif cita.estado == "cancelado":
                        estado_color = "#6c757d"
                    else:
                        estado_color = "#6c757d"

                    citas_preparadas.append({
                        "id": cita.id,
                        "paciente": cita.paciente,
                        "es_primera_vez": cita.id == cita.primera_cita_id,
                        "motivo": cita.motivo,
                        "procedimientos": [p.nombre for p in cita.procedimientos.all()],
                        "hora": cita.hora,
                        "hora_fin": cita.hora_fin,
                        "duracion": cita.duracion,
                        "odontologo": cita.profesionales_nombres,
                        "desglose": list(cita.desglose_tratamientos.all()),
                        "color": color_cita_por_motivo(cita.motivo),
                        "estado": cita.estado,
                        "estado_texto": estado_texto,
                        "estado_color": estado_color,
                    })

                celdas.append({
                    "ocupado": True,
                    "bloqueado": False,
                    "tipo_bloqueo": "",
                    "motivo_bloqueo": "",
                    "citas": citas_preparadas,
                    "fecha": dia,
                    "hora": hora,
                })
            else:
                celdas.append({
                    "ocupado": False,
                    "bloqueado": False,
                    "tipo_bloqueo": "",
                    "motivo_bloqueo": "",
                    "citas": [],
                    "fecha": dia,
                    "hora": hora,
                })

        filas.append({"hora": hora, "celdas": celdas})

    reservar_grilla(filas, todas_citas_reservadas, dias)

    resultados_paciente = []

    if q:
        filtro = Q()
        for palabra in q.split():
            filtro &= (
                Q(paciente__nombre__icontains=palabra) |
                Q(paciente__apellido__icontains=palabra) |
                Q(paciente__ci__icontains=palabra) |
                Q(paciente__telefono__icontains=palabra)
            )

        resultados_paciente = (
            Appointment.objects
            .filter(filtro)
            .filter((Q(desglose_tratamientos__odontologo_id=profesional) |
                     Q(desglose_tratamientos__isnull=True, odontologo_id=profesional)) if profesional else Q())
            .distinct()
            .select_related("paciente", "odontologo")
            .prefetch_related("procedimientos")
            .order_by("-fecha", "-hora")[:80]
        )

    semana_anterior = inicio_semana - timedelta(days=7)
    semana_siguiente = inicio_semana + timedelta(days=7)

    mini_fecha_str = request.GET.get("mini_fecha")

    if mini_fecha_str:
        try:
            mini_fecha_base = datetime.strptime(mini_fecha_str, "%Y-%m-%d").date()
        except ValueError:
            mini_fecha_base = fecha_base
    else:
        mini_fecha_base = fecha_base

    mini_prev_date = (mini_fecha_base.replace(day=1) - timedelta(days=1)).replace(day=1)

    if mini_fecha_base.month == 12:
        mini_next_date = mini_fecha_base.replace(year=mini_fecha_base.year + 1, month=1, day=1)
    else:
        mini_next_date = mini_fecha_base.replace(month=mini_fecha_base.month + 1, day=1)

    mini_cal = calendar.Calendar(firstweekday=0)
    mini_weeks_raw = mini_cal.monthdatescalendar(mini_fecha_base.year, mini_fecha_base.month)

    mini_inicio = mini_weeks_raw[0][0]
    mini_fin = mini_weeks_raw[-1][-1]

    fechas_con_citas = set(
        Appointment.objects
        .filter(fecha__range=[mini_inicio, mini_fin])
        .values_list("fecha", flat=True)
    )

    mini_weeks = []

    for semana in mini_weeks_raw:
        fila_semana = []

        for dia in semana:
            if dia.month != mini_fecha_base.month:
                fila_semana.append(None)
                continue

            fila_semana.append({
                "date": dia,
                "day": dia.day,
                "is_today": dia == hoy,
                "is_selected": dia == fecha_base,
                "has_appointments": dia in fechas_con_citas,
            })

        mini_weeks.append(fila_semana)

    MESES = [
        "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Setiembre", "Octubre", "Noviembre", "Diciembre"
    ]

    mini_mes_actual = {
        "label": f"{MESES[mini_fecha_base.month]} {mini_fecha_base.year}",
        "weeks": mini_weeks,
    }

    # 📝 Recordatorios: mostrar TODOS para no tener que ir día por día.
    # Se ordenan primero los pendientes, luego por fecha.
    recordatorios = (
        AgendaReminder.objects
        .all()
        .select_related("paciente")
        .order_by("realizado", "fecha", "-id")
    )

    pacientes_recordatorios = Patient.objects.all().order_by("apellido", "nombre")

    return render(
        request,
        "core/agenda_pro.html",
        {
            **_filtro_odontologo(request),
            "fecha_base": fecha_base,
            "inicio_semana": inicio_semana,
            "fin_semana": fin_semana,
            "dias": dias,
            "filas": filas,
            "semana_anterior": semana_anterior,
            "semana_siguiente": semana_siguiente,
            "q": q,
            "resultados_paciente": resultados_paciente,
            "mini_fecha_base": mini_fecha_base,
            "mini_prev_date": mini_prev_date,
            "mini_next_date": mini_next_date,
            "mini_mes_actual": mini_mes_actual,
            "bloqueos_por_dia": bloqueos_por_dia,
            "bloqueos_por_dia_str": bloqueos_por_dia_str,
            "recordatorios": recordatorios,
            "pacientes_recordatorios": pacientes_recordatorios,
        }
    )



# =============================
# 📝 RECORDATORIOS DE AGENDA
# =============================

def _agenda_reminder_redirect(request, fecha=None):
    next_url = request.POST.get("next") or request.GET.get("next")

    if next_url:
        return redirect(next_url)

    if fecha:
        return redirect(f"{reverse('agenda_pro')}?fecha={fecha.strftime('%Y-%m-%d')}")

    return redirect("agenda_pro")


def _agenda_reminder_fecha(fecha_str):
    if fecha_str:
        try:
            return datetime.strptime(fecha_str, "%Y-%m-%d").date()
        except ValueError:
            pass
    return timezone.localdate()


@require_POST
def agenda_reminder_create(request):
    titulo = request.POST.get("titulo", "").strip()
    descripcion = request.POST.get("descripcion", "").strip()
    prioridad = request.POST.get("prioridad", "normal").strip()
    fecha = _agenda_reminder_fecha(request.POST.get("fecha"))
    paciente_id = request.POST.get("paciente") or None

    prioridades_validas = {"normal", "importante", "urgente"}
    if prioridad not in prioridades_validas:
        prioridad = "normal"

    if not titulo:
        messages.error(request, "El recordatorio necesita un título.")
        return _agenda_reminder_redirect(request, fecha)

    paciente = None
    if paciente_id:
        paciente = Patient.objects.filter(id=paciente_id).first()

    AgendaReminder.objects.create(
        fecha=fecha,
        titulo=titulo,
        descripcion=descripcion,
        prioridad=prioridad,
        paciente=paciente,
    )

    messages.success(request, "Recordatorio creado correctamente.")
    return _agenda_reminder_redirect(request, fecha)


@require_POST
def agenda_reminder_edit(request, id):
    recordatorio = get_object_or_404(AgendaReminder, id=id)

    titulo = request.POST.get("titulo", "").strip()
    descripcion = request.POST.get("descripcion", "").strip()
    prioridad = request.POST.get("prioridad", "normal").strip()
    fecha = _agenda_reminder_fecha(request.POST.get("fecha"))
    paciente_id = request.POST.get("paciente") or None

    prioridades_validas = {"normal", "importante", "urgente"}
    if prioridad not in prioridades_validas:
        prioridad = "normal"

    if not titulo:
        messages.error(request, "El recordatorio necesita un título.")
        return _agenda_reminder_redirect(request, fecha)

    recordatorio.titulo = titulo
    recordatorio.descripcion = descripcion
    recordatorio.prioridad = prioridad
    recordatorio.fecha = fecha
    recordatorio.paciente = Patient.objects.filter(id=paciente_id).first() if paciente_id else None
    recordatorio.save()

    messages.success(request, "Recordatorio actualizado.")
    return _agenda_reminder_redirect(request, fecha)


@require_POST
def agenda_reminder_toggle(request, id):
    recordatorio = get_object_or_404(AgendaReminder, id=id)
    recordatorio.realizado = not recordatorio.realizado
    recordatorio.save(update_fields=["realizado", "actualizado"])

    return _agenda_reminder_redirect(request, recordatorio.fecha)


@require_POST
def agenda_reminder_delete(request, id):
    recordatorio = get_object_or_404(AgendaReminder, id=id)
    fecha = recordatorio.fecha
    recordatorio.delete()

    messages.success(request, "Recordatorio eliminado.")
    return _agenda_reminder_redirect(request, fecha)



def pacientes_inactivos(request):
    dias = int(request.GET.get("dias", 90))
    fecha_limite = timezone.now().date() - timedelta(days=dias)

    pacientes = Patient.objects.annotate(
        ultima_cita=Max("appointment__fecha")
    ).filter(
        ultima_cita__isnull=False,
        ultima_cita__lt=fecha_limite
    ).order_by("ultima_cita", "apellido", "nombre")

    pacientes_con_dias = []
    hoy = timezone.now().date()

    for paciente in pacientes:
        dias_sin_venir = (hoy - paciente.ultima_cita).days
        pacientes_con_dias.append({
            "id": paciente.id,
            "apellido": paciente.apellido,
            "nombre": paciente.nombre,
            "telefono": getattr(paciente, "telefono", ""),
            "ultima_cita": paciente.ultima_cita,
            "dias_sin_venir": dias_sin_venir,
        })

    context = {
        "pacientes": pacientes_con_dias,
        "dias": dias,
        "titulo": "Pacientes inactivos",
    }
    return render(request, "core/pacientes_inactivos.html", context)


from django.http import FileResponse
import os

def descargar_backup(request):
    ruta = "/opt/render/project/src/db_respaldo_cierre.sqlite3"
    return FileResponse(open(ruta, 'rb'), as_attachment=True, filename='backup.sqlite3')



def obtener_deuda_presupuestos_paciente(paciente):
    presupuestos = Budget.objects.filter(
        paciente=paciente,
        estado="confirmado"
    )

    total = Decimal("0")

    for p in presupuestos:
        try:
            saldo = p.saldo_pendiente or Decimal("0")
        except:
            saldo = Decimal("0")

        if saldo > 0:
            total += saldo

    return total


def deudores_general(request):
    """
    Pacientes deudores optimizado.
    Antes esta pantalla consultaba Cobros una vez por cada cita (/pagos/api/por-cita/),
    por eso la consola de Cobros no dejaba de cargar.

    Ahora:
    - Junta pacientes.
    - Consulta Cobros una sola vez por patient_id.
    - Calcula deuda real por paciente: total citas cobrables - total pagado.
    """
    query = request.GET.get("q", "").strip().lower()
    mostrar_archivados = request.GET.get("estado") == "archivados"
    from .debt_categories import CATEGORIAS, ETIQUETAS
    from .debt_views import desglosar_deudores
    categoria = request.GET.get("categoria", "todos")
    if categoria not in {"todos", "revisar", *dict(CATEGORIAS)}:
        categoria = "todos"

    citas = (
        Appointment.objects
        .exclude(estado="cancelado")
        .filter(monto_total__gt=0)
        .select_related("paciente")
        .only(
            "id",
            "paciente_id",
            "fecha",
            "hora",
            "paciente__nombre",
            "paciente__apellido",
            "paciente__archivado_deudores",
        )
        .order_by("fecha", "hora", "id")
    )

    pacientes_por_id = {}
    primera_cita_pendiente_por_id = {}
    ultima_fecha_por_id = {}

    for cita in citas.iterator(chunk_size=500):
        paciente = cita.paciente
        if paciente.archivado_deudores != mostrar_archivados:
            continue
        patient_id = paciente.id
        nombre = f"{paciente.apellido}, {paciente.nombre}".lower()


        if query and query not in nombre:
            continue

        pacientes_por_id[patient_id] = paciente

        if patient_id not in primera_cita_pendiente_por_id:
            primera_cita_pendiente_por_id[patient_id] = cita

        if patient_id not in ultima_fecha_por_id or cita.fecha > ultima_fecha_por_id[patient_id]:
            ultima_fecha_por_id[patient_id] = cita.fecha

    # Presupuestos confirmados también pueden generar deuda aunque no haya cita reciente.
    # Guardamos el TOTAL del presupuesto; los pagos se descontarán desde Cobros
    # una sola vez por paciente para no duplicar deuda.
    presupuestos_confirmados = list(
        Budget.objects
        .filter(estado="confirmado")
        .select_related("paciente")
        .prefetch_related("pagos", "ajustes", "transferencias_enviadas", "transferencias_recibidas")
    )

    total_presupuestos_por_id = {}
    total_pagado_presupuesto_local_por_id = {}

    for presupuesto in presupuestos_confirmados:
        paciente = presupuesto.paciente
        if paciente.archivado_deudores != mostrar_archivados:
            continue
        patient_id = paciente.id
        nombre = f"{paciente.apellido}, {paciente.nombre}".lower()


        if query and query not in nombre:
            continue

        total_presupuesto = _decimal_seguro(presupuesto.total_efectivo)
        if total_presupuesto <= 0:
            continue

        pacientes_por_id[patient_id] = paciente
        total_presupuestos_por_id[patient_id] = (
            total_presupuestos_por_id.get(patient_id, Decimal("0"))
            + total_presupuesto
        )
        total_pagado_presupuesto_local_por_id[patient_id] = (
            total_pagado_presupuesto_local_por_id.get(patient_id, Decimal("0"))
            + _decimal_seguro(presupuesto.total_pagado)
        )

        if patient_id not in ultima_fecha_por_id:
            ultima_fecha_por_id[patient_id] = presupuesto.fecha

    # El archivo también muestra pacientes archivados que ya no tengan citas
    # cobrables o presupuestos confirmados, para poder restaurarlos si hace falta.
    if mostrar_archivados:
        archivados = Patient.objects.filter(archivado_deudores=True).annotate(
            ultima_cita=Max("appointment__fecha")
        ).only("id", "nombre", "apellido", "archivado_deudores")
        for paciente in archivados:
            nombre = f"{paciente.apellido}, {paciente.nombre}".lower()
            if query and query not in nombre:
                continue
            pacientes_por_id.setdefault(paciente.id, paciente)
            if paciente.ultima_cita:
                ultima_fecha_por_id[paciente.id] = paciente.ultima_cita

    patient_ids = list(pacientes_por_id.keys())
    resumenes_cobros = obtener_resumen_cobros_pacientes_bulk(patient_ids)

    # Nunca convertir un fallo de conexión en pagos cero ni publicar un total parcial.
    if any(
        patient_id not in resumenes_cobros
        or resumenes_cobros[patient_id].get("ok") is False
        or "total_pagado" not in resumenes_cobros[patient_id]
        for patient_id in patient_ids
    ):
        return render(request, "core/deudores_general.html", {
            "deudores": [],
            "total_general": None,
            "query": query,
            "mostrar_archivados": mostrar_archivados,
            "pagos_no_disponibles": True,
        })

    # Calcula los cargos de todos los pacientes en bloques. Evita hacer una
    # consulta SQL por paciente al entrar a Deudores.
    totales_cobrables_por_id = {}
    for inicio in range(0, len(patient_ids), 500):
        ids_bloque = patient_ids[inicio:inicio + 500]
        filas_totales = (
            Appointment.objects
            .filter(paciente_id__in=ids_bloque)
            .exclude(estado="cancelado")
            .values("paciente_id")
            .annotate(total=Sum("monto_total"))
        )
        totales_cobrables_por_id.update({
            fila["paciente_id"]: _decimal_seguro(fila["total"])
            for fila in filas_totales
        })

    deudores = []

    for patient_id, paciente in pacientes_por_id.items():
        total_cobrable = totales_cobrables_por_id.get(
            patient_id,
            Decimal("0"),
        )
        total_pagado = _decimal_seguro(
            resumenes_cobros.get(patient_id, {}).get("total_pagado", 0)
        )

        deuda_citas = total_cobrable - total_pagado
        if deuda_citas < 0:
            deuda_citas = Decimal("0")

        total_presupuestos = total_presupuestos_por_id.get(
            patient_id,
            Decimal("0"),
        )
        total_pagado_local = total_pagado_presupuesto_local_por_id.get(
            patient_id,
            Decimal("0"),
        )
        total_pagado_reconocido = max(total_pagado, total_pagado_local + resumenes_cobros.get(patient_id, {}).get("ajuste_transferencias", Decimal("0")))

        deuda_presupuestos = total_presupuestos - total_pagado_reconocido
        if deuda_presupuestos < 0:
            deuda_presupuestos = Decimal("0")

        # Citas y presupuesto pueden corresponder al mismo tratamiento.
        # Tomamos el saldo mayor en vez de sumarlos para no duplicar deuda.
        deuda_total = max(deuda_citas, deuda_presupuestos)

        if deuda_total <= 0 and not mostrar_archivados:
            continue

        cita_pendiente = primera_cita_pendiente_por_id.get(patient_id)

        deudores.append({
            "patient_id": patient_id,
            "paciente": f"{paciente.apellido}, {paciente.nombre}",
            "deuda_citas": deuda_citas,
            "deuda_presupuestos": deuda_presupuestos,
            "deuda_total": deuda_total,
            "ultima_fecha": ultima_fecha_por_id.get(patient_id),
            "cita_pendiente_id": cita_pendiente.id if cita_pendiente else None,
        })

    deudores.sort(key=lambda x: x["deuda_total"], reverse=True)

    total_general = (
        sum((d["deuda_total"] for d in deudores), Decimal("0"))
        if not mostrar_archivados
        else Decimal("0")
    )

    deudores, totales_categoria = desglosar_deudores(deudores, resumenes_cobros, categoria)
    categorias = [
        {"clave": clave, "nombre": nombre, "total": totales_categoria[clave]}
        for clave, nombre in [*CATEGORIAS, ("revisar", "Por clasificar")]
    ]
    total_seccion = sum((d["deuda_mostrada"] for d in deudores), Decimal("0"))
    return render(
        request,
        "core/deudores_general.html",
        {
            "deudores": deudores,
            "total_general": total_general,
            "query": query,
            "mostrar_archivados": mostrar_archivados,
            "categoria": categoria,
            "categorias": categorias,
            "nombre_categoria": ETIQUETAS.get(categoria, "Todos"),
            "total_seccion": total_seccion,
        }
    )


def _redirigir_deudores(request, url_predeterminada):
    """Vuelve a una URL local indicada por el formulario, si es segura."""
    from django.utils.http import url_has_allowed_host_and_scheme

    destino = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(
        destino,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(destino)
    return redirect(url_predeterminada)


@require_POST
def deudor_archivar(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)
    if not paciente.archivado_deudores:
        paciente.archivado_deudores = True
        paciente.save(update_fields=["archivado_deudores"])
        messages.success(
            request,
            "Paciente archivado. Su deuda se conserva y deja de sumarse al total activo.",
        )
    return _redirigir_deudores(request, "deudores_general")


@require_POST
def deudor_restaurar(request, patient_id):
    paciente = get_object_or_404(Patient, id=patient_id)
    if paciente.archivado_deudores:
        paciente.archivado_deudores = False
        paciente.save(update_fields=["archivado_deudores"])
        messages.success(
            request,
            "Paciente restaurado. Su deuda vuelve a incluirse en el total activo.",
        )
    return _redirigir_deudores(request, "deudores_general")

def _detalle_cobros_paciente_sin_transferencias(paciente):
    """
    Obtiene el resumen financiero del paciente usando como fuente principal
    el endpoint rápido por patient_id, el mismo que utiliza Agenda/Deudores.

    Si existen movimientos modernos con patient_id, hace como máximo una
    consulta adicional al endpoint de detalle para recuperar devoluciones.
    Si no existen movimientos por patient_id, conserva la compatibilidad con
    pagos históricos buscando por los formatos de nombre antiguos.
    """
    cobros_base_url = getattr(
        settings,
        "SONRISAR_COBROS_BASE_URL",
        "https://sonrisar-cobros-1.onrender.com"
    ).rstrip("/")

    cobros_api_path = getattr(
        settings,
        "SONRISAR_COBROS_API_PACIENTE_PATH",
        "/pagos/api/por-paciente/"
    )

    # Fuente principal y rápida: exactamente el mismo resumen por patient_id
    # que ya usan Agenda del día y Pacientes deudores.
    resumen_rapido = _resumen_cobros_pacientes_bulk_sin_transferencias([paciente.id]).get(paciente.id, {})
    resumen_ok = bool(resumen_rapido.get("ok"))
    total_pagado_resumen = _decimal_seguro(
        resumen_rapido.get("total_pagado", 0)
    )
    cantidad_pagos_resumen = int(
        resumen_rapido.get("cantidad_pagos", 0) or 0
    )

    # Si el resumen rápido reconoce pagos del paciente, NO hacemos las tres
    # búsquedas históricas. Consultamos detalle solo una vez por patient_id
    # para conservar información de devoluciones cuando esté disponible.
    if resumen_ok and (total_pagado_resumen > 0 or cantidad_pagos_resumen > 0):
        try:
            response = requests.get(
                f"{cobros_base_url}{cobros_api_path}",
                params={"patient_id": paciente.id},
                timeout=8,
            )
            response.raise_for_status()
            data = response.json()

            if data.get("ok"):
                cantidad_devoluciones = int(
                    data.get("cantidad_devoluciones", 0) or 0
                )
                total_devuelto = _decimal_seguro(
                    data.get("total_devuelto", 0)
                )
                total_pagado_bruto = _decimal_seguro(
                    data.get(
                        "total_pagado_bruto",
                        total_pagado_resumen + total_devuelto,
                    )
                )

                return {
                    "ok": True,
                    "metodos_por_pago": {
                        str(p.get("id")): p.get("metodo_detallado") or p.get("metodo")
                        for p in data.get("pagos") or []
                        if str(p.get("patient_id")) == str(paciente.id)
                    },
                    # El total rápido es la fuente autoritativa para el saldo.
                    "total_pagado": total_pagado_resumen,
                    "total_pagado_bruto": total_pagado_bruto,
                    "total_devuelto": total_devuelto,
                    "cantidad_pagos": max(
                        cantidad_pagos_resumen,
                        int(data.get("total", data.get("cantidad_pagos", 0)) or 0),
                    ),
                    "cantidad_devoluciones": cantidad_devoluciones,
                    "devoluciones": data.get("devoluciones", []) or [],
                    "error": None,
                }
        except Exception:
            # Si falla solamente el detalle, el saldo sigue siendo válido
            # gracias al resumen rápido. No bloqueamos Finanzas del paciente.
            pass

        return {
            "ok": True,
            "total_pagado": total_pagado_resumen,
            "total_pagado_bruto": total_pagado_resumen,
            "total_devuelto": Decimal("0"),
            "cantidad_pagos": cantidad_pagos_resumen,
            "cantidad_devoluciones": 0,
            "devoluciones": [],
            "error": None,
        }

    # Compatibilidad con pagos históricos que todavía no tengan patient_id.
    consultas_historicas = [
        {"paciente": f"{paciente.apellido}, {paciente.nombre}".strip(", ")},
        {"paciente": f"{paciente.nombre} {paciente.apellido}".strip()},
    ]

    ultimo_error = resumen_rapido.get("error") if not resumen_ok else None

    for params in consultas_historicas:
        try:
            response = requests.get(
                f"{cobros_base_url}{cobros_api_path}",
                params=params,
                timeout=8,
            )
            response.raise_for_status()
            data = response.json()

            if not data.get("ok"):
                ultimo_error = data.get("error", "Respuesta inválida de Cobros")
                continue

            ultimo_error = None

            cantidad_pagos = int(
                data.get("total", data.get("cantidad_pagos", 0)) or 0
            )
            cantidad_devoluciones = int(
                data.get("cantidad_devoluciones", 0) or 0
            )

            if cantidad_pagos == 0 and cantidad_devoluciones == 0:
                continue

            return {
                "ok": True,
                "total_pagado": _decimal_seguro(data.get("total_pagado", 0)),
                "total_pagado_bruto": _decimal_seguro(
                    data.get("total_pagado_bruto", data.get("total_pagado", 0))
                ),
                "total_devuelto": _decimal_seguro(data.get("total_devuelto", 0)),
                "cantidad_pagos": cantidad_pagos,
                "cantidad_devoluciones": cantidad_devoluciones,
                "devoluciones": data.get("devoluciones", []) or [],
                "error": None,
            }

        except Exception as e:
            ultimo_error = str(e)

    if resumen_ok or ultimo_error is None:
        return {
            "ok": True,
            "total_pagado": Decimal("0"),
            "total_pagado_bruto": Decimal("0"),
            "total_devuelto": Decimal("0"),
            "cantidad_pagos": 0,
            "cantidad_devoluciones": 0,
            "devoluciones": [],
            "error": None,
        }

    return {
        "ok": False,
        "total_pagado": Decimal("0"),
        "total_pagado_bruto": Decimal("0"),
        "total_devuelto": Decimal("0"),
        "cantidad_pagos": 0,
        "cantidad_devoluciones": 0,
        "devoluciones": [],
        "error": f"No fue posible conectar con Sonrisar Cobros: {ultimo_error}",
    }

def patient_finances(request, id):
    """
    Ficha financiera del paciente.

    Pantalla liviana:
    - Usa datos locales de Sonrisar Pro para citas/presupuestos.
    - Consulta Sonrisar Cobros una sola vez por patient_id.
    - Usa el total pagado neto (pagos - devoluciones).
    - Muestra el historial de devoluciones sin borrar el pago original.
    """
    from .models import Replacement
    paciente = get_object_or_404(Patient, id=id)

    citas_cobrables = list(
        Appointment.objects
        .filter(paciente=paciente, monto_total__gt=0)
        .exclude(estado="cancelado")
        .prefetch_related("procedimientos")
        .order_by("-fecha", "-hora")
    )

    total_citas = Decimal("0")
    for cita in citas_cobrables:
        total_citas += _decimal_seguro(cita.monto_total)

    resumen_cobros = obtener_detalle_cobros_paciente(paciente)
    total_pagado_cobros = _decimal_seguro(resumen_cobros.get("total_pagado", 0))
    total_pagado_bruto_cobros = _decimal_seguro(resumen_cobros.get("total_pagado_bruto", 0))
    total_devuelto_cobros = _decimal_seguro(resumen_cobros.get("total_devuelto", 0))
    devoluciones_cobros = resumen_cobros.get("devoluciones", []) or []

    # Saldo financiero real del paciente.
    # total_pagado_cobros ya viene neto desde Cobros: pagos - devoluciones.
    diferencia_saldo = total_citas - total_pagado_cobros

    saldo_pendiente = max(diferencia_saldo, Decimal("0"))
    saldo_a_favor = max(-diferencia_saldo, Decimal("0"))

    # Se conserva saldo_actual por compatibilidad con cualquier uso existente.
    saldo_actual = saldo_pendiente

    presupuestos = list(
        Budget.objects
        .filter(paciente=paciente)
        .prefetch_related("items", "linkedreceipt_set", "pagos", "ajustes", "transferencias_enviadas", "transferencias_recibidas")
        .order_by("-fecha", "-id")
    )

    estados_aceptados = {"confirmado", "en_proceso", "entregado"}

    total_presupuestos_aceptados = Decimal("0")
    total_pagado_presupuestos = Decimal("0")
    saldo_presupuestos = Decimal("0")
    presupuestos_data = []
    movimientos_presupuesto = []
    from datetime import date, datetime
    metodos = resumen_cobros.get("metodos_por_pago", {})

    for presupuesto in presupuestos:
        total_original = _decimal_seguro(presupuesto.total)
        total_ajustes = _decimal_seguro(presupuesto.total_ajustes)
        total_presupuesto = _decimal_seguro(presupuesto.total_efectivo)
        total_pagado = _decimal_seguro(presupuesto.total_pagado)
        credito_recibido = _decimal_seguro(presupuesto.credito_recibido)
        credito_transferido = _decimal_seguro(presupuesto.credito_transferido)
        credito_disponible = _decimal_seguro(presupuesto.credito_disponible)
        saldo = _decimal_seguro(presupuesto.saldo_pendiente)

        if saldo < 0:
            saldo = Decimal("0")

        if presupuesto.estado in estados_aceptados:
            total_presupuestos_aceptados += total_presupuesto
            total_pagado_presupuestos += total_pagado
            saldo_presupuestos += saldo

        vinculados = list(presupuesto.linkedreceipt_set.all())
        for recibo in vinculados:
            try:
                fecha = datetime.strptime(recibo.fecha[:10], "%d/%m/%Y").date()
            except ValueError:
                fecha = date.min
            movimientos_presupuesto.append({
                "fecha": fecha, "fecha_cobros": recibo.fecha,
                "tipo": f"Cobros #{recibo.pago_id} · Presupuesto #{presupuesto.pk}",
                "concepto": recibo.concepto or "Pago vinculado",
                "metodo": metodos.get(str(recibo.pago_id)) or "Sin información",
                "monto": recibo.monto, "presupuesto_id": presupuesto.pk,
                "clase": "vinculado",
            })

        presupuestos_data.append({
            "vinculado": bool(vinculados),
            "id": presupuesto.id,
            "fecha": presupuesto.fecha,
            "diagnostico": presupuesto.diagnostico,
            "estado": presupuesto.estado,
            "estado_display": presupuesto.get_estado_display(),
            "total": total_presupuesto,
            "total_original": total_original,
            "total_ajustes": total_ajustes,
            "total_pagado": total_pagado,
            "credito_recibido": credito_recibido,
            "credito_transferido": credito_transferido,
            "credito_disponible": credito_disponible,
            "saldo": saldo,
            "aceptado": presupuesto.estado in estados_aceptados,
        })

        for pago in presupuesto.pagos.all():
            movimientos_presupuesto.append({
                "fecha": pago.fecha,
                "tipo": pago.get_tipo_display(),
                "concepto": pago.observacion or f"Pago presupuesto #{presupuesto.id}",
                "metodo": pago.get_metodo_pago_display() if pago.metodo_pago else "—",
                "monto": _decimal_seguro(pago.monto),
                "presupuesto_id": presupuesto.id,
                "clase": "pago",
            })

        for ajuste in presupuesto.ajustes.all():
            movimientos_presupuesto.append({
                "fecha": ajuste.fecha,
                "tipo": "Ajuste de presupuesto",
                "concepto": ajuste.motivo,
                "metodo": "Administrativo",
                "monto": _decimal_seguro(ajuste.monto),
                "presupuesto_id": presupuesto.id,
                "clase": "ajuste",
            })

        for transferencia in presupuesto.transferencias_enviadas.all():
            movimientos_presupuesto.append({
                "fecha": transferencia.fecha,
                "tipo": "Crédito transferido",
                "concepto": transferencia.motivo or f"Al presupuesto #{transferencia.presupuesto_destino_id}",
                "metodo": f"#{presupuesto.id} → #{transferencia.presupuesto_destino_id}",
                "monto": -_decimal_seguro(transferencia.monto),
                "presupuesto_id": presupuesto.id,
                "clase": "transferencia",
            })

        for transferencia in presupuesto.transferencias_recibidas.all():
            movimientos_presupuesto.append({
                "fecha": transferencia.fecha,
                "tipo": "Crédito recibido",
                "concepto": transferencia.motivo or f"Desde presupuesto #{transferencia.presupuesto_origen_id}",
                "metodo": f"#{transferencia.presupuesto_origen_id} → #{presupuesto.id}",
                "monto": _decimal_seguro(transferencia.monto),
                "presupuesto_id": presupuesto.id,
                "clase": "transferencia",
            })

    movimientos_presupuesto.sort(
        key=lambda m: (m["fecha"], m["presupuesto_id"]),
        reverse=True,
    )

    # El saldo de citas conserva el cálculo de cobros netos menos cargos.
    # El presupuesto incluye prestaciones todavía no realizadas; su saldo se
    # muestra por separado y no reemplaza el saldo disponible de las citas.
    # Sus pagos tampoco se agregan: pueden reflejar los mismos cobros.

    citas_data = []
    for cita in citas_cobrables[:60]:
        procedimientos = ", ".join([p.nombre for p in cita.procedimientos.all()])
        citas_data.append({
            "id": cita.id,
            "fecha": cita.fecha,
            "hora": cita.hora,
            "motivo": cita.motivo,
            "procedimientos": procedimientos,
            "estado": cita.estado,
            "estado_display": cita.get_estado_display(),
            "monto_total": _decimal_seguro(cita.monto_total),
        })

    return render(
        request,
        "core/patient_finances.html",
        {
            "paciente": paciente,
            "cambios_protesis": Replacement.objects.filter(destino__paciente=paciente).select_related("item", "destino").order_by("-creado"),
            "total_citas": total_citas,
            "total_pagado_cobros": resumen_cobros.get("total_pagado_sin_transferencias", total_pagado_cobros),
            "transferencias_saldo": _transferencias_paciente(paciente.id),
            "ajuste_transferencias": resumen_cobros.get("ajuste_transferencias", Decimal("0")),
            "total_pagado_bruto_cobros": total_pagado_bruto_cobros,
            "total_devuelto_cobros": total_devuelto_cobros,
            "devoluciones_cobros": devoluciones_cobros,
            "saldo_actual": saldo_actual,
            "saldo_pendiente": saldo_pendiente,
            "saldo_a_favor": saldo_a_favor,
            "cobros_error": resumen_cobros.get("error"),
            "cobros_ok": resumen_cobros.get("ok", False),
            "cantidad_pagos_cobros": resumen_cobros.get("cantidad_pagos", 0),
            "cantidad_devoluciones_cobros": resumen_cobros.get("cantidad_devoluciones", 0),
            "total_presupuestos_aceptados": total_presupuestos_aceptados,
            "total_pagado_presupuestos": total_pagado_presupuestos,
            "saldo_presupuestos": saldo_presupuestos,
            "ajustables": [p for p in presupuestos_data if not p["vinculado"]],
            "presupuestos": presupuestos_data,
            "movimientos_presupuesto": movimientos_presupuesto,
            "citas": citas_data,
        }
    )


# FINANZAS_2026_05_23 


# ============================
# BLOQUEAR / DESBLOQUEAR DÍA
# ============================

@require_POST
@transaction.atomic
def bloquear_dia(request):

    fecha = request.POST.get("fecha")
    motivo = request.POST.get("motivo", "Día bloqueado")

    if not fecha:
        messages.error(request, "Fecha inválida.")
        return redirect("agenda_pro")

    try:
        fecha_obj = datetime.strptime(
            fecha,
            "%Y-%m-%d"
        ).date()

    except ValueError:
        messages.error(request, "Fecha inválida.")
        return redirect("agenda_pro")

    bloquear_agenda_fecha(fecha_obj)
    DayBlock.objects.get_or_create(
        fecha=fecha_obj,
        defaults={
            "motivo": motivo
        }
    )

    messages.success(
        request,
        "Día bloqueado correctamente."
    )

    return redirect(
        f"{reverse('agenda_pro')}?fecha={fecha_obj.strftime('%Y-%m-%d')}"
    )


@require_POST
def desbloquear_dia(request):

    fecha = request.POST.get("fecha")

    if not fecha:
        return redirect("agenda_pro")

    try:
        fecha_obj = datetime.strptime(
            fecha,
            "%Y-%m-%d"
        ).date()

    except ValueError:
        return redirect("agenda_pro")

    DayBlock.objects.filter(
        fecha=fecha_obj
    ).delete()

    messages.success(
        request,
        "Día desbloqueado."
    )

    return redirect(
        f"{reverse('agenda_pro')}?fecha={fecha_obj.strftime('%Y-%m-%d')}"
    )

# ============================
# BLOQUEAR / DESBLOQUEAR HORARIO
# ============================

@require_POST
@transaction.atomic
def bloquear_horario(request):
    fecha_str = request.POST.get("fecha", "").strip()
    hora_str = request.POST.get("hora", "").strip()
    motivo = request.POST.get("motivo", "").strip() or "Horario bloqueado"

    try:
        fecha_obj = datetime.strptime(fecha_str, "%Y-%m-%d").date()
        hora_obj = datetime.strptime(hora_str, "%H:%M").time()
    except ValueError:
        messages.error(request, "Fecha u hora inválida.")
        return redirect("agenda_pro")

    if DayBlock.objects.filter(fecha=fecha_obj).exists():
        messages.error(request, "Ese día ya está bloqueado completamente.")
        return redirect(f"{reverse('agenda_pro')}?fecha={fecha_obj.strftime('%Y-%m-%d')}")

    if en_descanso(fecha_obj, hora_obj):
        messages.error(request, "Ese horario ya corresponde al descanso.")
        return redirect(f"{reverse('agenda_pro')}?fecha={fecha_obj.strftime('%Y-%m-%d')}")

    bloquear_agenda_fecha(fecha_obj)
    # No bloquear ninguna parte de una cita de duración variable.
    siguiente = next((h for h in horarios_para_fecha(fecha_obj) if h > hora_obj), time(20))
    if any(se_cruzan(minutos(c.hora), minutos(c.hora) + c.duracion,
                      minutos(hora_obj), minutos(siguiente))
           for c in Appointment.objects.filter(fecha=fecha_obj).exclude(estado__in=["cancelado", "sin_respuesta"])):
        messages.error(request, "No se puede bloquear: ya existe una cita en ese horario.")
        return redirect(f"{reverse('agenda_pro')}?fecha={fecha_obj.strftime('%Y-%m-%d')}")

    bloqueo, creado = TimeBlock.objects.get_or_create(
        fecha=fecha_obj,
        hora=hora_obj,
        defaults={"motivo": motivo}
    )

    if not creado and bloqueo.motivo != motivo:
        bloqueo.motivo = motivo
        bloqueo.save(update_fields=["motivo"])

    messages.success(request, f"Horario {hora_str} bloqueado.")
    return redirect(f"{reverse('agenda_pro')}?fecha={fecha_obj.strftime('%Y-%m-%d')}")


@require_POST
def desbloquear_horario(request):
    fecha_str = request.POST.get("fecha", "").strip()
    hora_str = request.POST.get("hora", "").strip()

    try:
        fecha_obj = datetime.strptime(fecha_str, "%Y-%m-%d").date()
        hora_obj = datetime.strptime(hora_str, "%H:%M").time()
    except ValueError:
        messages.error(request, "Fecha u hora inválida.")
        return redirect("agenda_pro")

    TimeBlock.objects.filter(fecha=fecha_obj, hora=hora_obj).delete()
    messages.success(request, f"Horario {hora_str} desbloqueado.")
    return redirect(f"{reverse('agenda_pro')}?fecha={fecha_obj.strftime('%Y-%m-%d')}")


# =============================
# 📊 ESTADÍSTICAS SONRISAR PRO
# =============================

def estadisticas(request):
    from .statistics import statistics_context
    return render(request, "core/estadisticas.html", statistics_context(request.GET))


def csrf_failure(request, reason=""):
    print(
        f"CSRF_FAILURE path={request.path} reason={reason} "
        f"origin={request.headers.get('Origin', '')} "
        f"referer={request.headers.get('Referer', '')} "
        f"cookie_present={bool(request.COOKIES.get(settings.CSRF_COOKIE_NAME))}",
        flush=True,
    )
    from django.views.csrf import csrf_failure as default_csrf_failure
    return default_csrf_failure(request, reason=reason)


# Transferencias de saldo entre pacientes. El registro vive en Pro, que conoce
# los cargos clínicos; Cobros conserva exclusivamente los ingresos originales.
def _transferencias_paciente(patient_id):
    from .models import PatientCreditTransfer
    return PatientCreditTransfer.objects.filter(
        Q(origen_id=patient_id) | Q(destino_id=patient_id)
    ).select_related("origen", "destino")


def _aplicar_transferencias(resumenes):
    from .models import PatientCreditTransfer
    ids = list(resumenes)
    ajustes = {}
    for movimiento in PatientCreditTransfer.objects.filter(
        Q(origen_id__in=ids) | Q(destino_id__in=ids)
    ):
        ajustes[movimiento.origen_id] = ajustes.get(movimiento.origen_id, Decimal("0")) - movimiento.monto
        ajustes[movimiento.destino_id] = ajustes.get(movimiento.destino_id, Decimal("0")) + movimiento.monto
    for patient_id, resumen in resumenes.items():
        original = _decimal_seguro(resumen.get("total_pagado", 0))
        resumen["total_pagado_sin_transferencias"] = original
        resumen["ajuste_transferencias"] = ajustes.get(patient_id, Decimal("0"))
        if resumen.get("ok"):
            resumen["total_pagado"] = original + resumen["ajuste_transferencias"]
    return resumenes


def obtener_resumen_cobros_pacientes_bulk(patient_ids):
    return _aplicar_transferencias(_resumen_cobros_pacientes_bulk_sin_transferencias(patient_ids))


def obtener_detalle_cobros_paciente(paciente):
    return _aplicar_transferencias({paciente.id: _detalle_cobros_paciente_sin_transferencias(paciente)})[paciente.id]


@login_required
def patient_credit_transfer(request, id):
    import uuid
    from django import forms
    from django.core.exceptions import PermissionDenied
    from activity.middleware import manager
    from .models import PatientCreditTransfer

    if not manager(request.user):
        raise PermissionDenied("Solo los responsables pueden transferir saldos.")
    origen = get_object_or_404(Patient, pk=id)

    class PatientChoiceField(forms.ModelChoiceField):
        def label_from_instance(self, paciente):
            return f"{paciente} · C.I. {paciente.ci or 'sin documento'} · Ficha {paciente.pk}"

    class TransferForm(forms.Form):
        destino = PatientChoiceField(queryset=Patient.objects.exclude(pk=id), widget=forms.HiddenInput, label="Paciente que recibe el saldo")
        monto = forms.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"), label="Importe a transferir ($)")
        motivo = forms.CharField(max_length=250, label="Tratamiento o motivo")
        autorizado = forms.BooleanField(label="Confirmo que el titular del saldo autorizó este traspaso")
        solicitud = forms.UUIDField(widget=forms.HiddenInput)

    form = TransferForm(request.POST if request.method == "POST" else None, initial={"solicitud": uuid.uuid4()})
    if request.method == "POST" and form.is_valid():
        datos = form.cleaned_data
        with transaction.atomic():
            # Mismo orden en todas las transferencias: evita bloqueos cruzados.
            list(Patient.objects.select_for_update().filter(pk__in=[id, datos["destino"].pk]).order_by("pk"))
            anterior = PatientCreditTransfer.objects.filter(solicitud=datos["solicitud"]).first()
            if anterior:
                if (anterior.origen_id, anterior.destino_id, anterior.monto, anterior.motivo) != (id, datos["destino"].pk, datos["monto"], datos["motivo"]):
                    form.add_error(None, "La solicitud ya fue utilizada. Volvé a abrir el formulario.")
                else:
                    messages.info(request, "Esta transferencia ya estaba registrada; no se duplicó.")
                    return redirect("patient_finances", id=id)
            else:
                resumen = obtener_detalle_cobros_paciente(origen)
                if not resumen.get("ok"):
                    form.add_error(None, "No se pudo confirmar el saldo en Cobros. Intentá nuevamente.")
                else:
                    cargos = obtener_total_cobrable_paciente_desde_pro(origen)
                    disponible = max(_decimal_seguro(resumen.get("total_pagado", 0)) - cargos, Decimal("0"))
                    if datos["monto"] > disponible:
                        form.add_error("monto", f"El saldo disponible es ${disponible:.2f}.")
                    else:
                        PatientCreditTransfer.objects.create(origen=origen, destino=datos["destino"], monto=datos["monto"], motivo=datos["motivo"], usuario=request.user.get_username(), solicitud=datos["solicitud"])
                        messages.success(request, f"Se transfirieron ${datos['monto']:.2f} a {datos['destino']}. No se generaron movimientos de caja.")
                        return redirect("patient_finances", id=id)
    resumen = obtener_detalle_cobros_paciente(origen)
    disponible = None
    if resumen.get("ok"):
        disponible = max(_decimal_seguro(resumen.get("total_pagado", 0)) - obtener_total_cobrable_paciente_desde_pro(origen), Decimal("0"))
    seleccionado = None
    destino_id = str(form["destino"].value() or "")
    if destino_id.isdigit():
        seleccionado = form.fields["destino"].queryset.filter(pk=destino_id).first()
    return render(request, "core/patient_credit_transfer.html", {
        "paciente": origen, "form": form, "disponible": disponible,
        "destinatario_seleccionado": seleccionado,
    })

