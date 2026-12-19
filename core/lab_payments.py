from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django import forms
from django.contrib import messages
from django.shortcuts import render

UY = ZoneInfo("America/Montevideo")


def today():
    return datetime.now(UY).date()


class PaymentForm(forms.Form):
    fecha_pago = forms.DateField(required=False, input_formats=["%Y-%m-%d"])
    laboratorio = forms.CharField(required=False, max_length=120)
    costo = forms.DecimalField(required=False, min_value=0, decimal_places=2, max_digits=12)

    def clean_fecha_pago(self):
        value = self.cleaned_data["fecha_pago"]
        if value and value > today():
            raise forms.ValidationError("La fecha no puede ser futura.")
        return value

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from activity.middleware import manager
from .models import Prosthesis, LabPaymentMark


def select_deliveries(items, filtro):
    visible = []
    for item in items:
        item.marca_lab = next(iter(item.marcas_laboratorio.all()), None)
        mark = item.marca_lab
        if mark and mark.costo is not None and item.monto_total:
            item.margen_lab = item.monto_total - mark.costo
        delivered = item.estado == "entregada"
        paid = bool(item.marca_lab and item.marca_lab.pagada)
        if {"activas": not delivered, "entregadas": delivered,
            "lab_sin_marcar": delivered and not paid and not (mark and mark.pendiente),
            "lab_pendientes": bool(delivered and mark and mark.pendiente),
            "lab_pagadas": delivered and paid}.get(filtro, True):
            visible.append(item)
    return visible


@login_required
@require_POST
@transaction.atomic
def mark_lab(request, id):
    if not manager(request.user):
        raise PermissionDenied
    item = get_object_or_404(Prosthesis.objects.select_for_update(), pk=id)
    last = item.marcas_laboratorio.first()
    action = request.POST.get("accion")
    paid = bool(last and last.pagada)
    form = PaymentForm(request.POST)
    valid_actions = ("deshacer", "editar") if paid else ("pagar", "pendiente")
    if item.estado != "entregada":
        messages.error(request, "Solo se puede marcar una prótesis entregada.")
    elif (request.POST.get("version") != str(last.pk if last else 0)
          or action not in valid_actions):
        messages.warning(request, "Revisá el estado actualizado del pago al laboratorio.")
    elif action == "deshacer":
        LabPaymentMark.objects.create(protesis=item, pagada=False,
            laboratorio=last.laboratorio, costo=last.costo, usuario=request.user.get_username())
        messages.success(request, "Marca retirada. El trabajo queda sin marcar.")
    elif not form.is_valid():
        messages.error(request, "Revisá la fecha y el costo. No se guardaron cambios.")
    elif action != "pendiente" and not form.cleaned_data["fecha_pago"]:
        messages.error(request, "Elegí la fecha efectiva del pago.")
    else:
        values = form.cleaned_data
        pending = action == "pendiente"
        LabPaymentMark.objects.create(protesis=item, pagada=not pending, pendiente=pending,
            fecha_pago=None if pending else values["fecha_pago"], costo=values["costo"],
            laboratorio=values["laboratorio"], usuario=request.user.get_username())
        messages.success(request, "Pendiente guardado." if pending else "Pago al laboratorio guardado.")
    filtro = request.POST.get("filtro")
    if filtro not in ("todas", "entregadas", "lab_sin_marcar", "lab_pagadas", "lab_pendientes"):
        filtro = "entregadas"
    return redirect(f"{reverse('protesis_list')}?filtro={filtro}")


def summary(items, month):
    paid, outstanding, undated = [], [], []
    for item in items:
        mark = item.marca_lab
        if not mark:
            continue
        if mark.pagada and not mark.fecha_pago:
            undated.append(item)
        elif mark.pagada and mark.fecha_pago.isoformat()[:7] == month:
            paid.append(item)
        elif mark.pendiente and item.estado == "entregada":
            outstanding.append(item)

    def group(title, rows):
        costs = [x.marca_lab.costo for x in rows if x.marca_lab.costo is not None]
        return dict(title=title, rows=rows, total=sum(costs, Decimal("0")),
                    missing=len(rows) - len(costs))

    return [group("Pagos del mes", paid), group("Pendientes actuales de todos los meses", outstanding),
            group("Pagos anteriores sin fecha efectiva", undated)]


@login_required
def report(request):
    if not manager(request.user):
        raise PermissionDenied
    month = request.GET.get("mes", "")
    try:
        month = date.fromisoformat(month + "-01").isoformat()[:7]
    except ValueError:
        month = today().isoformat()[:7]
    items = Prosthesis.objects.select_related("paciente").prefetch_related(
        "marcas_laboratorio").order_by("-pk")
    return render(request, "core/lab_report.html", {
        "month": month, "groups": summary(select_deliveries(items, "todas"), month)})
