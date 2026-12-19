from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import Prosthesis


def read_payment(pk):
    key = f"prosthesis:net:v2:{pk}"
    value = cache.get(key)
    if value is not None:
        return value
    base = getattr(settings, "SONRISAR_COBROS_BASE_URL", "http://127.0.0.1:8001")
    path = getattr(settings, "SONRISAR_COBROS_API_PROTESIS_PATH", "/pagos/api/por-protesis/")
    try:
        response = requests.get(base.rstrip("/") + path, params={"protesis_id": pk}, timeout=1.5)
        response.raise_for_status()
        data = response.json()
        if not data.get("ok") or str(data.get("protesis_id")) != str(pk):
            return None
        value = Decimal(str(data["total_pagado"]))
        if not value.is_finite():
            return None
    except (requests.RequestException, ValueError, KeyError, InvalidOperation, AttributeError):
        return None
    cache.set(key, value, 30)
    return value


@login_required
@never_cache
@require_GET
def balances(request):
    ids = request.GET.get("ids", "").split(",")
    if len(ids) > 8 or not all(x.isascii() and x.isdigit() and len(x) <= 18 for x in ids):
        return JsonResponse({"error": "Selección inválida"}, status=400)
    amounts = dict(Prosthesis.objects.filter(pk__in=ids).values_list("pk", "monto_total"))
    rows = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for pk, paid in zip(amounts, pool.map(read_payment, amounts)):
            if paid is not None:
                rows[pk] = {"paid": paid, "balance": max(Decimal(0), (amounts[pk] or 0) - paid)}
    return JsonResponse({"rows": rows})
