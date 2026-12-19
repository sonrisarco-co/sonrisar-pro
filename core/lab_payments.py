from django.contrib import messages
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
        delivered = item.estado == "entregada"
        paid = bool(item.marca_lab and item.marca_lab.pagada)
        if {"activas": not delivered, "entregadas": delivered,
            "lab_sin_marcar": delivered and not paid,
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
    if item.estado != "entregada":
        messages.error(request, "Solo se puede marcar una prótesis entregada.")
    elif (request.POST.get("version") != str(last.pk if last else 0)
          or action != ("deshacer" if paid else "pagar")):
        messages.warning(request, "Revisá el estado actualizado del pago al laboratorio.")
    else:
        LabPaymentMark.objects.create(protesis=item, pagada=not paid,
            usuario=request.user.get_username())
        messages.success(request, "Marca de pago retirada." if paid else "Pago al laboratorio marcado.")
    filtro = request.POST.get("filtro")
    if filtro not in ("todas", "entregadas", "lab_sin_marcar", "lab_pagadas"):
        filtro = "entregadas"
    return redirect(f"{reverse('protesis_list')}?filtro={filtro}")
