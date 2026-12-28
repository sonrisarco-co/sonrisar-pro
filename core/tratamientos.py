"""Seguimiento por procedimiento de las atenciones efectivas de Geisha."""
from django.db import transaction
from .models import Appointment, TratamientoGeisha


@transaction.atomic
def sincronizar_tratamientos(cita_id, using="default"):
    cita = (Appointment.objects.using(using).select_for_update()
            .select_related("odontologo").filter(pk=cita_id).first())
    if not cita or cita.estado != "asistio":
        return
    detalle = list(cita.desglose_tratamientos.select_related("odontologo", "procedimiento").all())
    if detalle:
        nombres = {d.clave_geisha: d.procedimiento.nombre for d in detalle if d.odontologo.codigo == "geisha"}
        importes = {d.clave_geisha: d.importe for d in detalle if d.odontologo.codigo == "geisha"}
    elif cita.odontologo.codigo == "geisha":
        procedimientos = list(cita.procedimientos.using(using).all())
        nombres = {f"procedimiento:{p.pk}": p.nombre for p in procedimientos}
        if not nombres:
            nombres = {"motivo": cita.motivo.strip() or "Atención odontológica"}
        importes = {}
    else:
        return
    registros = TratamientoGeisha.objects.using(using)
    for clave, nombre in nombres.items():
        defaults = {"nombre": nombre}
        if clave in importes:
            defaults["importe"] = importes[clave]
        registro, creado = registros.get_or_create(cita=cita, clave=clave, defaults=defaults)
        if not creado:
            cambios = []
            if registro.nombre != nombre:
                registro.nombre = nombre
                cambios.append("nombre")
            if clave in importes and registro.importe != importes[clave] and not (
                    registro.cobros_asignados.exists() or hasattr(registro, "comision_pagada")):
                registro.importe = importes[clave]
                cambios.append("importe")
            if cambios:
                registro.save(using=using, update_fields=cambios)
    sobrantes = registros.filter(cita=cita).exclude(clave__in=nombres).filter(
        cobros_asignados__isnull=True, comision_pagada__isnull=True)
    # Conserva los registros históricos manuales. En el desglose los importes
    # proceden de las líneas de la cita y se pueden corregir antes de liquidar.
    if not detalle:
        sobrantes = sobrantes.filter(importe__isnull=True)
    sobrantes.delete()
