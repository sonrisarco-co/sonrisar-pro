import json
from decimal import Decimal
from urllib.request import urlopen

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction, IntegrityError
from django.shortcuts import get_object_or_404, render, redirect
from activity.middleware import manager
from .models import (Patient, Appointment, Budget, BudgetItem, Prosthesis,
                     LinkedReceipt, Replacement)


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def receipts(patient):
    base = getattr(settings, "SONRISAR_COBROS_BASE_URL", "https://sonrisar-cobros-1.onrender.com").rstrip("/")
    path = getattr(settings, "SONRISAR_COBROS_API_PACIENTE_PATH", "/pagos/api/por-paciente/")
    with urlopen(f"{base}{path}?patient_id={patient.pk}", timeout=6) as response:
        data = json.load(response)
    require(data.get("ok") and str(data.get("patient_id")) == str(patient.pk),
            "No se pudo verificar la identidad en Cobros.")
    require(not data["cantidad_devoluciones"], "Revisá las devoluciones antes de conciliar.")
    return {str(p["id"]): p for p in data["pagos"]
            if str(p["patient_id"]) == str(patient.pk) and Decimal(p["monto"]) > 0}


def net_amount(gross, credit):
    require(0 < credit <= gross, "El crédito supera el cargo de destino o es cero.")
    return gross - credit


@transaction.atomic
def apply_choice(patient, post, available, user):
    Patient.objects.select_for_update().get(pk=patient.pk)
    budgets = Budget.objects.select_for_update().filter(paciente=patient).exclude(estado="cancelado")
    if post["action"] == "link":
        b = budgets.get(pk=int(post["budget"]))
        ids = set(post.getlist("payment"))
        require(ids and ids <= available.keys(), "Seleccioná pagos vigentes.")
        require(not LinkedReceipt.objects.filter(pago_id__in=ids).exists(), "Pago ya asociado.")
        total = sum(Decimal(available[i]["monto"]) for i in ids)
        require(not b.ajustes.exists() and not b.credito_transferido and not b.credito_recibido,
                "Revisá los ajustes y transferencias antes de vincular.")
        require(not b.pagos.exists() and total <= b.saldo_pendiente,
                "Revisá pagos manuales o importes superiores al saldo.")
        for i in ids:
            p = available[i]
            LinkedReceipt.objects.create(presupuesto=b, pago_id=i, fecha=p["fecha"],
                monto=Decimal(p["monto"]), concepto=p["concepto"], usuario=user)
        return

    require(post["action"] == "replace", "Acción inválida.")
    item = BudgetItem.objects.select_for_update().get(pk=int(post["item"]), presupuesto__paciente=patient)
    b = budgets.get(pk=item.presupuesto_id)
    linked = list(b.linkedreceipt_set.all())
    require(linked and all(str(r.pago_id) in available and
            Decimal(available[str(r.pago_id)]["monto"]) == r.monto for r in linked),
            "Verificá los vínculos con Cobros.")
    require(b.total_pagado == b.total and not b.ajustes.exists() and
            not b.credito_transferido and not b.credito_recibido and
            sum(i.total_item for i in b.items.all()) == b.total,
            "Se requiere un presupuesto cubierto sin ajustes ni transferencias.")
    charges = Appointment.objects.select_for_update().filter(paciente=patient).exclude(estado="cancelado")
    source = charges.get(pk=int(post["source"]))
    target = charges.get(pk=int(post["target"]))
    require(source.pk != target.pk and source.fecha <= target.fecha and source.monto_total == b.total,
            "Elegí el cargo original completo y un cargo posterior distinto.")
    require(not Replacement.objects.filter(item=item).exists() and
            not Replacement.objects.filter(destino=target).exists(), "Sustitución ya registrada.")
    require(not Replacement.objects.filter(origen=source).exclude(item__presupuesto=b).exists(),
            "El cargo de origen corresponde a otro presupuesto.")
    require(not Replacement.objects.filter(destino=source).exists() and
            not Replacement.objects.filter(origen=target).exists(), "Revisá los cargos ya utilizados.")
    gross = target.monto_total
    net = net_amount(gross, item.total_item)
    reason = post["reason"].strip()
    require(0 < len(reason) <= 240, "Ingresá un motivo válido.")
    prosthesis = None
    if post.get("prosthesis"):
        prosthesis = Prosthesis.objects.select_for_update().get(pk=int(post["prosthesis"]), paciente=patient)
        require(prosthesis.monto_total in (None, 0, gross), "Revisá el valor de la prótesis.")
        prosthesis.monto_total = net
        prosthesis.save(update_fields=["monto_total"])
    Replacement.objects.create(item=item, origen=source, destino=target, protesis=prosthesis,
        bruto=gross, credito=item.total_item, motivo=reason, usuario=user)
    target.monto_total = net
    target.save(update_fields=["monto_total"])


@login_required
def reconcile(request, id):
    from django.core.exceptions import ObjectDoesNotExist
    if not manager(request.user):
        raise PermissionDenied
    patient = get_object_or_404(Patient, pk=id)
    error = ""
    available = {}
    try:
        available = receipts(patient)
        if request.method == "POST":
            apply_choice(patient, request.POST, available, request.user.get_username())
            return redirect("reconcile", id=id)
    except ValidationError as exc:
        error = exc.messages[0]
    except (IntegrityError, ObjectDoesNotExist, ValueError, KeyError):
        error = "Selección inválida o ya utilizada. Revisá los vínculos."
    except (OSError, AttributeError):
        error = "No se pudo consultar Cobros. No se aplicaron cambios."
    used = set(LinkedReceipt.objects.filter(pago_id__in=available).values_list("pago_id", flat=True))
    return render(request, "core/reconcile.html", dict(patient=patient, error=error,
        payments=[p for p in available.values() if int(p["id"]) not in used],
        budgets=Budget.objects.filter(paciente=patient).exclude(estado="cancelado").prefetch_related("items"),
        charges=Appointment.objects.filter(paciente=patient, monto_total__gt=0).exclude(estado="cancelado"),
        prostheses=Prosthesis.objects.filter(paciente=patient),
        history=Replacement.objects.filter(destino__paciente=patient).select_related("item", "destino")))
