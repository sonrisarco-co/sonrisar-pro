"""Importes finales desde Agenda del día, sin modificar tratamientos ni turnos."""
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import JsonResponse

from .models import TratamientoGeisha

MAXIMO = Decimal("99999999.99")


def _importe(valor):
    """Decimal opcional, sin redondear silenciosamente ni aceptar NaN."""
    return forms.DecimalField(required=False, max_digits=10, decimal_places=2,
                              min_value=Decimal("0"), max_value=MAXIMO).clean(valor)


def actualizar_importes_desglosados(cita, lineas, datos):
    """El llamador mantiene un bloqueo de la cita y una transacción atómica."""
    def error(texto, status=400):
        return JsonResponse({"success": False, "error": texto}, status=status)

    if cita.estado in {"cancelado", "no_asistio", "sin_respuesta"}:
        return error("Esta cita no está activa. Revisá su estado antes de actualizar los importes.", 409)
    # El cliente envía todos los importes y sus valores originales, incluyendo blancos.
    ids = {f"importe_{linea.pk}" for linea in lineas}
    if {k for k in datos if k.startswith("importe_")} != ids:
        return error("La lista de tratamientos cambió. Actualizá la agenda y volvé a intentar.", 409)
    cambios = []
    nuevos = []
    try:
        for linea in lineas:
            clave = f"importe_{linea.pk}"
            original = f"original_{linea.pk}"
            if original not in datos or _importe(datos[original]) != linea.importe:
                return error("Otro usuario modificó los importes. Cerrá y actualizá la agenda.", 409)
            importe = _importe(datos[clave])
            nuevos.append(importe)
            if importe != linea.importe:
                cambios.append((linea, importe))
    except ValidationError:
        return error("Ingresá importes válidos (hasta dos decimales). Dejá vacío para definir más adelante.")

    definidos = [i for i in nuevos if i is not None]
    total = sum(definidos, Decimal("0"))
    if total > MAXIMO:
        return error("El total supera el máximo permitido.")
    if cambios:
        # No alterar el importe de un tratamiento con fondos asignados o comisión liquidada.
        registros_bloqueados = set(TratamientoGeisha.objects.filter(cita=cita).filter(
            Q(cobros_asignados__isnull=False) | Q(comision_pagada__isnull=False)
        ).values_list("clave", flat=True))
        if any(linea.odontologo.codigo == "geisha" and linea.clave_geisha in registros_bloqueados
               for linea, _ in cambios):
            return error("Un tratamiento de Geisha tiene cobros asignados o comisión pagada. Su importe está bloqueado.", 409)
        from .views import _obtener_pagos_cobros_citas_bulk, _decimal_seguro
        resumen = _obtener_pagos_cobros_citas_bulk([cita.pk])
        if resumen is None or cita.pk not in resumen:
            return error("No se pudo verificar Cobros. Volvé a intentar antes de modificar importes.", 409)
        info = resumen[cita.pk]
        ids_cambiados = {str(linea.pk) for linea, _ in cambios}
        if any(str(p.get("tratamiento_cita_id")) in ids_cambiados for p in info.get("pagos", [])):
            return error("Un tratamiento modificado ya tiene cobros individuales. Revisá sus pagos antes de cambiar el importe.", 409)
        if _decimal_seguro(info.get("total_pagado", 0)) > 0 and any(i is None and l.importe is not None for l, i in cambios):
            return error("Hay cobros en la cita. No se puede volver a dejar un importe pendiente.", 409)
        for linea, importe in cambios:
            linea.importe = importe
            linea.save(update_fields=["importe"])
        cita.monto_total = total if definidos else None
        # Actualiza el total, el seguimiento de Geisha (por señales) y la agenda en vivo.
        cita.save(update_fields=["monto_total"])
    return JsonResponse({"success": True, "monto_total": str(total) if definidos else None})
