from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.db import IntegrityError, transaction
from django.http import JsonResponse, QueryDict
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from activity.middleware import manager
from .models import Appointment, Budget
from .reconciliation import apply_choice, receipts


def candidates(patient_id):
    names = ["Prótesis", "Protesis", "prótesis", "protesis"]
    return Appointment.objects.filter(
        Q(motivo__in=names) | Q(procedimientos__nombre__in=names),
        paciente_id=patient_id,
        monto_total__gt=0, protesis_agenda__isnull=True, replacement__isnull=True,
    ).exclude(estado__in=["cancelado", "no_asistio", "sin_respuesta"]).distinct().prefetch_related("procedimientos").order_by("-fecha", "-hora", "-pk")


@login_required
@never_cache
@require_GET
def prices(request, patient_id):
    return JsonResponse({"options": [
        {"id": a.pk, "date": a.fecha.strftime("%d/%m/%Y") + a.hora.strftime(" %H:%M"),
         "mixed": a.procedimientos.count() > 1 or a.motivo.lower() not in ("prótesis", "protesis", ""),
         "price": str(a.monto_total)} for a in candidates(patient_id)
    ]})


def save_new(form, post):
    try:
        with transaction.atomic():
            obj = form.save(commit=False)
            if post.get("source_visit"):
                visit = Appointment.objects.select_for_update().get(
                    pk=int(post["source_visit"]), paciente_id=obj.paciente_id)
                if not candidates(obj.paciente_id).filter(pk=visit.pk).exists() or (
                        str(visit.monto_total) != post.get("source_price")):
                    raise ValueError
                obj.cita_origen = visit
            obj.save()
            form.save_m2m()
        return True
    except (ValueError, Appointment.DoesNotExist, IntegrityError):
        form.add_error(None, "La cita cambió o ya se utilizó. Volvé a seleccionar el paciente.")
        return False


def budget_step(request, visit, params):
    if not manager(request.user) or visit.estado == "cancelado":
        return
    choices = [b for b in Budget.objects.filter(paciente=visit.paciente).exclude(
        estado="cancelado").prefetch_related("pagos", "ajustes", "linkedreceipt_set",
        "transferencias_enviadas", "transferencias_recibidas", "items")
        if not b.pagos.all() and not b.ajustes.all() and not b.credito_recibido
        and not b.credito_transferido and b.saldo_pendiente > 0]
    if not choices:
        return
    selected = request.POST.get("budget")
    if selected == "none":
        return
    if selected in {str(b.pk) for b in choices}:
        params["budget_token"] = signing.dumps([visit.pk, visit.paciente_id, int(selected),
            request.user.pk], salt="appointment-budget")
        return
    return render(request, "core/choose_budget.html", {"visit": visit, "budgets": choices})


def link_return(request, visit):
    token = request.GET.get("budget_token")
    if not token:
        return
    try:
        aid, pid, bid, uid = signing.loads(token, salt="appointment-budget", max_age=7200)
        if (aid, pid, uid) != (visit.pk, visit.paciente_id, request.user.pk) or not manager(request.user):
            raise ValueError
        payment = request.GET["pago_id"]
        data = receipts(visit.paciente)
        if (request.GET.get("cobro") != "ok" or visit.estado == "cancelado"
                or str(data[payment]["appointment_id"]) != str(aid) or data[payment].get("es_agrupado")):
            raise ValueError
        post = QueryDict(mutable=True)
        post.update({"action": "link", "budget": str(bid), "payment": payment})
        apply_choice(visit.paciente, post, data, request.user.get_username())
        messages.success(request, f"Pago vinculado al presupuesto #{bid}.")
    except (ValueError, KeyError, OSError, ValidationError, Budget.DoesNotExist,
            IntegrityError, signing.BadSignature):
        messages.warning(request, "Verificá la vinculación en Finanzas. No repitas el cobro.")
