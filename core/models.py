from django.db import models
from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

# 🧑‍⚕️ PACIENTES
class Patient(models.Model):
    nombre = models.CharField(max_length=100)
    apellido = models.CharField(max_length=100)
    ci = models.CharField(max_length=30)
    fecha_nacimiento = models.DateField(null=True, blank=True)
    telefono = models.CharField(max_length=50)
    email = models.EmailField(blank=True)
    direccion = models.CharField(max_length=200, blank=True)
    archivado_deudores = models.BooleanField(
        "Archivado en Deudores",
        default=False,
        db_index=True,
    )

    def __str__(self):
        return f"{self.apellido}, {self.nombre}"


class Procedure(models.Model):
    nombre = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "Procedimiento"
        verbose_name_plural = "Procedimientos"

    def __str__(self):
        return self.nombre


class Odontologo(models.Model):
    codigo = models.SlugField(unique=True)
    nombre = models.CharField(max_length=100)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "Odontólogo"
        verbose_name_plural = "Odontólogos"

    def __str__(self):
        return self.nombre


def odontologo_principal_id():
    return Odontologo.objects.get_or_create(
        codigo="rodrigo", defaults={"nombre": "Rodrigo"}
    )[0].pk


class Appointment(models.Model):
    ESTADOS = [
        ("pendiente", "Pendiente"),
        ("En espera", "En espera"),
        ("confirmado", "Confirmado"),
        ("sin_respuesta", "Sin respuesta"),
        ("asistio", "Asistió"),
        ("no_asistio", "No asistió"),
        ("cancelado", "Cancelado"),
    ]

    paciente = models.ForeignKey(Patient, on_delete=models.CASCADE)
    odontologo = models.ForeignKey(
        Odontologo, on_delete=models.PROTECT, default=odontologo_principal_id,
        verbose_name="Odontólogo", related_name="citas",
    )
    fecha = models.DateField()
    hora = models.TimeField()
    duracion = models.PositiveSmallIntegerField(
        "Duración", choices=[(15, "15 minutos"), (30, "30 minutos"),
                              (45, "45 minutos"), (60, "60 minutos")],
        default=30,
    )
    motivo = models.CharField(max_length=200)
    procedimientos = models.ManyToManyField(
        Procedure,
        blank=True,
        related_name="appointments",
        verbose_name="Procedimientos"
    )
    estado = models.CharField(max_length=20, choices=ESTADOS, default="pendiente")
    pagado = models.BooleanField(default=False)
    observaciones = models.TextField(blank=True)

    # Indica que desde esta cita se guardó/actualizó la Historia Clínica.
    # Es independiente del estado de asistencia de la cita.
    historia_actualizada = models.BooleanField(default=False)

    deuda_categoria = models.CharField(
        "Categoría de deuda / pago", max_length=20, default="auto",
        choices=[("auto", "Automático según el tratamiento"),
                 ("general", "General"), ("protesis", "Prótesis"),
                 ("endodoncia", "Endodoncias"), ("corona", "Coronas")],
    )

    monto_total = models.DecimalField(
        "Monto total",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        default=0
    )

    class Meta:
        ordering = ["fecha", "hora"]

    @property
    def hora_fin(self):
        from datetime import datetime, timedelta
        return (datetime.combine(self.fecha, self.hora)
                + timedelta(minutes=self.duracion)).time()

    @property
    def profesionales_nombres(self):
        desglose = list(self.desglose_tratamientos.all())
        if not desglose:
            return str(self.odontologo)
        profesionales = {d.odontologo_id: d.odontologo.nombre for d in desglose}
        # Principal primero si también atiende algún procedimiento.
        return " · ".join(profesionales[k] for k in sorted(
            profesionales, key=lambda k: (k != self.odontologo_id, k)))

    def incluye_odontologo(self, pk):
        desglose = list(self.desglose_tratamientos.all())
        return any(str(d.odontologo_id) == str(pk) for d in desglose) if desglose else str(self.odontologo_id) == str(pk)

    def clean(self):
        super().clean()
        from .scheduling import validar_reserva
        validar_reserva(self)

    def __str__(self):
        return f"{self.paciente} - {self.fecha} {self.hora}"


class AppointmentTreatment(models.Model):
    """Desglose opcional. Las citas históricas sin filas conservan su lógica."""
    cita = models.ForeignKey(Appointment, on_delete=models.CASCADE, related_name="desglose_tratamientos")
    procedimiento = models.ForeignKey(Procedure, on_delete=models.PROTECT)
    odontologo = models.ForeignKey(Odontologo, on_delete=models.PROTECT)
    # Vacío: aún no se definió el precio. Cero: tratamiento sin costo.
    importe = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["procedimiento__nombre", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["cita", "procedimiento"], name="cita_procedimiento_desglose_unico"),
            models.CheckConstraint(condition=models.Q(importe__gte=0), name="cita_procedimiento_importe_no_negativo"),
        ]

    @property
    def clave_geisha(self):
        return f"procedimiento:{self.procedimiento_id}"


# 🚫 BLOQUEO DE DÍAS

class DayBlock(models.Model):
    fecha = models.DateField(unique=True)

    motivo = models.CharField(
        max_length=200,
        default="Día bloqueado"
    )

    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.fecha} - {self.motivo}"


# ⏰ BLOQUEO DE HORARIOS INDIVIDUALES
class TimeBlock(models.Model):
    fecha = models.DateField()
    hora = models.TimeField()
    motivo = models.CharField(
        max_length=200,
        default="Horario bloqueado"
    )
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha", "hora"]
        constraints = [
            models.UniqueConstraint(
                fields=["fecha", "hora"],
                name="unique_time_block_fecha_hora"
            )
        ]

    def __str__(self):
        return f"{self.fecha} {self.hora.strftime('%H:%M')} - {self.motivo}"




# 📝 RECORDATORIOS DE AGENDA
class AgendaReminder(models.Model):

    PRIORIDADES = [
        ("normal", "Normal"),
        ("importante", "Importante"),
        ("urgente", "Urgente"),
    ]

    fecha = models.DateField()
    titulo = models.CharField(max_length=200)
    descripcion = models.TextField(blank=True)
    prioridad = models.CharField(
        max_length=20,
        choices=PRIORIDADES,
        default="normal"
    )
    paciente = models.ForeignKey(
        Patient,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agenda_recordatorios"
    )
    realizado = models.BooleanField(default=False)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["realizado", "fecha", "-id"]
        verbose_name = "Recordatorio de agenda"
        verbose_name_plural = "Recordatorios de agenda"

    def __str__(self):
        return f"{self.fecha} - {self.titulo}"

# 📋 HISTORIA CLÍNICA

class ClinicalRecord(models.Model):
    paciente = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="clinical_records"
    )
    fecha = models.DateField(default=timezone.localdate)

    # -------------------------
    # 📝 CLÍNICO BÁSICO
    # -------------------------
    motivo = models.CharField(max_length=200)
    diagnostico = models.TextField(blank=True)

    # 👉 AHORA SOLO PLAN
    tratamiento = models.TextField(blank=True)

    # 👉 NUEVO CAMPO
    evolucion = models.TextField(blank=True)

    observaciones = models.TextField(blank=True)

    # -------------------------
    # 🩺 ANTECEDENTES
    # -------------------------
    diabetes = models.BooleanField(default=False)
    hta = models.BooleanField(default=False)
    cardiopatia = models.BooleanField(default=False)
    ninguno = models.BooleanField(default=False)
    otros_antecedentes = models.CharField(max_length=200, blank=True)

    medicacion_actual = models.TextField(blank=True)
    alergias = models.TextField(blank=True)
    cirugias_previas = models.TextField(blank=True)

    # -------------------------
    # 📈 PRONÓSTICO
    # -------------------------
    PRONOSTICO_CHOICES = [
        ("bueno", "Bueno"),
        ("reservado", "Reservado"),
        ("malo", "Malo"),
    ]
    pronostico = models.CharField(
        max_length=10,
        choices=PRONOSTICO_CHOICES,
        blank=True
    )

    # -------------------------
    # ✍️ CONSENTIMIENTO
    # -------------------------
    consentimiento_explicado = models.BooleanField(default=False)
    consentimiento_aceptado = models.BooleanField(default=False)
    consentimiento_firma = models.BooleanField(default=False)

    def __str__(self):
        return f"Historia {self.paciente} ({self.fecha})"
        

# 📌 AVISOS CLÍNICOS IMPORTANTES DEL PACIENTE
class ClinicalAlert(models.Model):
    paciente = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="clinical_alerts"
    )
    titulo = models.CharField(max_length=200)
    detalle = models.TextField(blank=True)
    fecha_revision = models.DateField(null=True, blank=True)
    realizado = models.BooleanField(default=False)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["realizado", "fecha_revision", "-creado"]
        verbose_name = "Aviso clínico"
        verbose_name_plural = "Avisos clínicos"

    def __str__(self):
        return f"{self.paciente} - {self.titulo}"


class OdontogramTooth(models.Model):

    ESTADOS = [
        ("sano", "Sano"),
        ("caries", "Caries"),
        ("obturado", "Obturado"),
        ("corona", "Corona"),
        ("endodoncia", "Endodoncia"),
        ("implante", "Implante"),
        ("extraccion", "Extracción"),
        ("ausente", "Ausente"),
        ("movilidad", "Movilidad"),
    ]

    paciente = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="odontograma"
    )

    numero = models.CharField(max_length=5)
    estado = models.CharField(max_length=20, choices=ESTADOS, default="sano")

    pos_x = models.FloatField(default=0)
    pos_y = models.FloatField(default=0)

    def __str__(self):
        return f"{self.numero} - {self.estado}"


class OdontogramaCara(models.Model):

    CARAS = [
        ("vestibular", "Vestibular"),
        ("mesial", "Mesial"),
        ("distal", "Distal"),
        ("oclusal", "Oclusal / Incisal"),
        ("palatino_lingual", "Palatino / Lingual"),
    ]

    ESTADOS = [
        ("caries", "Caries"),
        ("obturado", "Obturado"),
        ("corona", "Corona"),
        ("endodoncia", "Endodoncia"),
        ("implante", "Implante"),
        ("extraccion", "Extracción indicada"),
        ("ausente", "Ausente"),
        ("sano", "Sano"),
    ]

    paciente = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="odontograma_caras"
    )

    pieza = models.CharField(max_length=5)
    cara = models.CharField(max_length=30, choices=CARAS)
    estado = models.CharField(max_length=30, choices=ESTADOS)

    observacion = models.CharField(max_length=255, blank=True)
    fecha = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["pieza", "cara"]
        unique_together = ("paciente", "pieza", "cara")

    def __str__(self):
        return f"{self.paciente} - {self.pieza} - {self.cara} - {self.estado}"



# 💰 PRESUPUESTOS
from decimal import Decimal

class Budget(models.Model):
    ESTADO_CHOICES = [
        ("pendiente", "Pendiente"),
        ("confirmado", "Confirmado"),
        ("en_proceso", "En proceso"),
        ("entregado", "Entregado"),
        ("cancelado", "Cancelado"),
    ]

    paciente = models.ForeignKey(Patient, on_delete=models.CASCADE)
    fecha = models.DateField(auto_now_add=True)
    diagnostico = models.TextField()
    total = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    observaciones = models.TextField(blank=True)
    estado = models.CharField(
        max_length=20,
        choices=ESTADO_CHOICES,
        default="pendiente"
    )

    def __str__(self):
        return f"Presupuesto {self.paciente} - ${self.total}"

    @property
    def total_pagado(self):
        return (sum((p.monto for p in self.pagos.all()), Decimal("0.00"))
                + sum((p.monto for p in self.linkedreceipt_set.all()), Decimal("0.00")))

    @property
    def total_ajustes(self):
        return sum((a.monto for a in self.ajustes.all()), Decimal("0.00"))

    @property
    def total_efectivo(self):
        return max((self.total or Decimal("0.00")) + self.total_ajustes, Decimal("0.00"))

    @property
    def credito_recibido(self):
        return sum((t.monto for t in self.transferencias_recibidas.all()), Decimal("0.00"))

    @property
    def credito_transferido(self):
        return sum((t.monto for t in self.transferencias_enviadas.all()), Decimal("0.00"))

    @property
    def credito_disponible(self):
        disponible = (
            self.total_pagado
            + self.credito_recibido
            - self.total_efectivo
            - self.credito_transferido
        )
        return max(disponible, Decimal("0.00"))

    @property
    def saldo_pendiente(self):
        saldo = self.total_efectivo - self.total_pagado - self.credito_recibido
        return max(saldo, Decimal("0.00"))


class BudgetItem(models.Model):
    presupuesto = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name="items")
    concepto = models.CharField(max_length=200)
    cantidad = models.IntegerField(default=1)
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    total_item = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.concepto} ({self.cantidad} x {self.valor})"



class BudgetPayment(models.Model):
    METODO_CHOICES = [
        ("efectivo", "Efectivo"),
        ("transferencia", "Transferencia"),
        ("debito", "Débito"),
        ("credito", "Crédito"),
    ]

    TIPO_CHOICES = [
        ("sena", "Seña"),
        ("pago_parcial", "Pago parcial"),
        ("pago_final", "Pago final"),
    ]

    presupuesto = models.ForeignKey(
        Budget,
        on_delete=models.CASCADE,
        related_name="pagos"
    )
    fecha = models.DateField(default=timezone.now)
    monto = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    metodo_pago = models.CharField(
        max_length=30,
        choices=METODO_CHOICES,
        blank=True,
        null=True
    )
    tipo = models.CharField(
        max_length=20,
        choices=TIPO_CHOICES,
        default="sena"
    )
    observacion = models.CharField(max_length=255, blank=True, null=True)

    def __str__(self):
        return f"Pago {self.monto} - Presupuesto #{self.presupuesto.id}"


class BudgetAdjustment(models.Model):
    presupuesto = models.ForeignKey(
        Budget,
        on_delete=models.PROTECT,
        related_name="ajustes",
    )
    fecha = models.DateField(default=timezone.now)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    motivo = models.CharField(max_length=255)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]

    def clean(self):
        super().clean()
        if self.monto is None or self.monto == 0:
            raise ValidationError({"monto": "El ajuste no puede ser cero."})
        total_resultante = (self.presupuesto.total or Decimal("0.00")) + self.monto
        otros = self.presupuesto.ajustes.exclude(pk=self.pk).aggregate(
            total=models.Sum("monto")
        )["total"] or Decimal("0.00")
        total_efectivo_resultante = total_resultante + otros
        if total_efectivo_resultante < 0:
            raise ValidationError({"monto": "El ajuste no puede dejar el presupuesto con total negativo."})
        fondos = self.presupuesto.total_pagado + self.presupuesto.credito_recibido
        if self.presupuesto.credito_transferido > max(
            fondos - total_efectivo_resultante,
            Decimal("0.00"),
        ):
            raise ValidationError({
                "monto": "El ajuste dejaría sin respaldo una transferencia de crédito ya registrada."
            })

    def __str__(self):
        return f"Ajuste {self.monto} - Presupuesto #{self.presupuesto_id}"


class BudgetCreditTransfer(models.Model):
    presupuesto_origen = models.ForeignKey(
        Budget,
        on_delete=models.PROTECT,
        related_name="transferencias_enviadas",
    )
    presupuesto_destino = models.ForeignKey(
        Budget,
        on_delete=models.PROTECT,
        related_name="transferencias_recibidas",
    )
    fecha = models.DateField(default=timezone.now)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    motivo = models.CharField(max_length=255)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(monto__gt=0),
                name="budget_credit_transfer_monto_positivo",
            ),
            models.CheckConstraint(
                condition=~models.Q(presupuesto_origen=models.F("presupuesto_destino")),
                name="budget_credit_transfer_presupuestos_distintos",
            ),
        ]

    def clean(self):
        super().clean()
        if self.monto is None or self.monto <= 0:
            raise ValidationError({"monto": "El monto debe ser mayor a cero."})
        if self.presupuesto_origen_id == self.presupuesto_destino_id:
            raise ValidationError("El presupuesto de origen y destino deben ser distintos.")
        if (
            self.presupuesto_origen_id
            and self.presupuesto_destino_id
            and self.presupuesto_origen.paciente_id != self.presupuesto_destino.paciente_id
        ):
            raise ValidationError("Solo se puede transferir crédito entre presupuestos del mismo paciente.")

    def __str__(self):
        return (
            f"Transferencia {self.monto}: presupuesto "
            f"#{self.presupuesto_origen_id} a #{self.presupuesto_destino_id}"
        )
        

# 💳 PAGOS
class Payment(models.Model):
    paciente = models.ForeignKey(Patient, on_delete=models.CASCADE)
    fecha = models.DateField(auto_now_add=True)
    concepto = models.CharField(max_length=200)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    metodo = models.CharField(max_length=50, choices=[
        ("efectivo", "Efectivo"),
        ("tarjeta", "Tarjeta"),
        ("transferencia", "Transferencia"),
    ])

    def __str__(self):
        return f"Pago {self.paciente} - ${self.monto}"


# 🦷 PRÓTESIS
class Prosthesis(models.Model):
    cita_origen = models.OneToOneField(
        Appointment, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="protesis_agenda", editable=False,
    )

    TIPOS_PROTESIS = [
        ("removible", "Prótesis removible"),
        ("fija", "Rehabilitación fija"),
        ("ortodoncia", "Ortodoncia y otros"),
        ("reparacion", "Reparación / Rebase"),
        ("otro", "Otro"),
    ]

    ETAPAS_PROTESIS = [
        ("impresion", "Impresión / toma de impresión"),
        ("cubeta", "Cubeta individual"),
        ("rodete", "Rodete / placa articular"),
        ("prueba_dientes", "Prueba de dientes"),
        ("enfilado", "Enfilado"),
        ("terminacion", "Terminación"),
        ("entrega", "Entrega"),
    ]

    ESTADOS_PROTESIS = [
        ("laboratorio", "En laboratorio"),
        ("proceso", "En proceso"),
        ("prueba", "En consultorio"),
        ("entrega", "Lista para entrega"),
        ("entregada", "Entregada"),
    ]

    paciente = models.ForeignKey(Patient, on_delete=models.CASCADE)

    tipo_protesis = models.CharField(
        "Tipo de prótesis",
        max_length=50,
        choices=TIPOS_PROTESIS,
        default="otro"
    )

    trabajo = models.CharField(
        "Trabajo solicitado",
        max_length=200,
        blank=True
    )

    # Cada fila representa una parte del mismo trabajo clínico. Se conserva
    # ``tipo_protesis`` y ``trabajo`` como cabecera para que Cobros y las
    # órdenes ya existentes sigan usando exactamente el mismo identificador.
    trabajos_unificados = models.JSONField(
        "Trabajos incluidos",
        default=list,
        blank=True,
    )

    color = models.CharField(
        "Color",
        max_length=100,
        blank=True,
        default="",
    )

    monto_total = models.DecimalField(
        "Monto total",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        default=0
    )

    fecha_inicio = models.DateField(
        "Fecha de inicio / toma de impresión",
        blank=True,
        null=True
    )

    etapa = models.CharField(
        "Etapa actual",
        max_length=50,
        choices=ETAPAS_PROTESIS,
        default="impresion"
    )

    estado = models.CharField(
        "Estado",
        max_length=20,
        choices=ESTADOS_PROTESIS,
        default="laboratorio"
    )

    # Se mantiene para no romper órdenes o pantallas anteriores.
    fecha_envio = models.DateField(blank=True, null=True)
    fecha_retorno = models.DateField(blank=True, null=True)

    observaciones = models.TextField(blank=True)

    @property
    def total_pagado(self):
        import json
        from urllib.request import urlopen
        from urllib.error import URLError, HTTPError
        from django.conf import settings

        cobros_base_url = getattr(
            settings,
            "SONRISAR_COBROS_BASE_URL",
            "http://127.0.0.1:8001"
        ).rstrip("/")

        api_url = (
            f"{cobros_base_url}"
            f"/pagos/api/por-protesis/"
            f"?protesis_id={self.id}"
        )

        try:
            with urlopen(api_url, timeout=4) as response:
                data = json.loads(response.read().decode("utf-8"))

            if data.get("ok"):
                return Decimal(str(data.get("total_pagado", "0")))

        except (URLError, HTTPError, TimeoutError, ValueError, json.JSONDecodeError):
            return Decimal("0.00")

        return Decimal("0.00")


    @property
    def saldo_pendiente(self):
        total = self.monto_total or Decimal("0.00")
        saldo = total - self.total_pagado

        if saldo < Decimal("0.00"):
            return Decimal("0.00")

        return saldo

    def __str__(self):
        return f"{self.get_tipo_protesis_display()} - {self.paciente}"

    @property
    def trabajos_detalle(self):
        """Devuelve los trabajos del caso, también para registros históricos."""
        etiquetas_tipo = dict(self.TIPOS_PROTESIS)
        etiquetas_trabajo = {
            "protesis_completa": "Prótesis completa",
            "parcial_cromo": "Prótesis parcial cromo",
            "parcial_acrilica": "Prótesis parcial acrílica",
            "protesis_flexible": "Prótesis flexible",
            "provisorio_placa": "Provisorio a placa",
            "corona_unitaria": "Corona unitaria",
            "puente_fijo": "Puente fijo",
            "jacket": "Jacket",
            "perno_munon": "Perno muñón",
            "incrustacion": "Incrustación",
            "provisorio_fijo": "Provisorio fijo",
            "contencion": "Contención",
            "placa_neuromiorrelajante": "Placa neuromiorrelajante",
            "reparacion": "Reparación",
            "rebase": "Rebase",
            "agregado_diente": "Agregado de diente",
            "agregado_gancho": "Agregado de gancho",
        }
        trabajos = self.trabajos_unificados or []
        if not trabajos:
            trabajos = [{
                "tipo": self.tipo_protesis,
                "trabajo": self.trabajo,
                "arcada": "",
            }]

        resultado = []
        for item in trabajos:
            tipo = item.get("tipo", "")
            trabajo = item.get("trabajo", "")
            arcada = item.get("arcada", "")
            if not tipo or not trabajo:
                continue
            resultado.append({
                "tipo": tipo,
                "tipo_label": etiquetas_tipo.get(tipo, tipo),
                "trabajo": trabajo,
                "trabajo_label": etiquetas_trabajo.get(trabajo, trabajo),
                "arcada": arcada,
                "arcada_label": dict(OrdenLaboratorio.ARCADAS).get(arcada, ""),
            })
        return resultado

class OrdenLaboratorio(models.Model):

    ESTADOS = [
        ("pendiente", "Pendiente"),
        ("laboratorio", "En laboratorio"),
        ("lista", "Lista para retirar"),
        ("entregada", "Entregada"),
    ]

    ARCADAS = [
        ("", "Seleccionar arcada"),
        ("superior", "Superior"),
        ("inferior", "Inferior"),
        ("ambas", "Ambas"),
    ]

    protesis = models.ForeignKey(
        Prosthesis,
        on_delete=models.CASCADE,
        related_name="ordenes_laboratorio"
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default="pendiente"
    )

    fecha = models.DateField(auto_now_add=True)

    # =========================
    # ORDEN DE LABORATORIO V2
    # =========================
    arcada = models.CharField(
        "Arcada",
        max_length=20,
        choices=ARCADAS,
        blank=True,
        default=""
    )
    piezas_removible = models.CharField(max_length=100, blank=True)
    piezas_fija = models.CharField(max_length=100, blank=True)
    odontologo = models.CharField(max_length=150, blank=True, default="Dr. Rodrigo Suma")

    # Removible
    parcial_cromo = models.BooleanField(default=False)
    parcial_acrilica = models.BooleanField(default=False)
    agregado_diente = models.BooleanField(default=False)
    agregado_gancho = models.BooleanField(default=False)

    # Fija
    corona_unitaria = models.BooleanField(default=False)
    provisorio_fijo = models.BooleanField(default=False)

    # Material enviado V2
    impresion_primaria = models.BooleanField(default=False)
    antagonista = models.BooleanField(default=False)
    enfilado_enviado = models.BooleanField(default=False)
    modelo_trabajo = models.BooleanField(default=False)

    # Solicito V2
    solicita_cubeta_individual = models.BooleanField(default=False)
    solicita_placa_articular = models.BooleanField(default=False)
    solicita_enfilado = models.BooleanField(default=False)
    solicita_terminacion = models.BooleanField(default=False)
    solicita_cromo = models.BooleanField(default=False)
    prueba_estructura = models.BooleanField(default=False)
    prueba_estetica = models.BooleanField(default=False)
    glaseado = models.BooleanField(default=False)
    solicita_bizcocho = models.BooleanField(default=False)

    # Material de prótesis fija
    material_metal = models.BooleanField(default=False)
    material_acrilico = models.BooleanField(default=False)
    material_ceromero = models.BooleanField(default=False)
    material_ceramica = models.BooleanField(default=False)
    material_zirconio = models.BooleanField(default=False)
    material_disilicato = models.BooleanField(default=False)

    # =========================
    # CAMPOS ANTERIORES
    # Se conservan para no perder órdenes existentes.
    # =========================
    protesis_completa = models.BooleanField(default=False)
    protesis_completa_sup = models.BooleanField(default=False)
    protesis_completa_inf = models.BooleanField(default=False)

    protesis_parcial = models.BooleanField(default=False)
    protesis_parcial_sup = models.BooleanField(default=False)
    protesis_parcial_inf = models.BooleanField(default=False)

    protesis_flexible = models.BooleanField(default=False)
    protesis_flexible_sup = models.BooleanField(default=False)
    protesis_flexible_inf = models.BooleanField(default=False)

    cromo = models.BooleanField(default=False)
    cromo_sup = models.BooleanField(default=False)
    cromo_inf = models.BooleanField(default=False)

    provisorio_placa = models.BooleanField(default=False)
    provisorio_placa_sup = models.BooleanField(default=False)
    provisorio_placa_inf = models.BooleanField(default=False)

    reparacion = models.BooleanField(default=False)
    rebasado = models.BooleanField(default=False)
    cubeta_individual = models.BooleanField(default=False)
    placa_articular = models.BooleanField(default=False)
    enfilado = models.BooleanField(default=False)
    terminacion = models.BooleanField(default=False)
    removible_otros = models.BooleanField(default=False)
    removible_otros_texto = models.CharField(max_length=255, blank=True)

    perno_metalico = models.BooleanField(default=False)
    incrustacion = models.BooleanField(default=False)
    jacket = models.BooleanField(default=False)
    corona = models.BooleanField(default=False)
    puente_fijo = models.BooleanField(default=False)

    contencion = models.BooleanField(default=False)
    contencion_sup = models.BooleanField(default=False)
    contencion_inf = models.BooleanField(default=False)

    placa_relajacion = models.BooleanField(default=False)
    placa_relajacion_sup = models.BooleanField(default=False)
    placa_relajacion_inf = models.BooleanField(default=False)

    ortodoncia_otros = models.BooleanField(default=False)
    ortodoncia_otros_texto = models.CharField(max_length=255, blank=True)

    impresion_inicial = models.BooleanField(default=False)
    impresion_inicial_sup = models.BooleanField(default=False)
    impresion_inicial_inf = models.BooleanField(default=False)

    impresion_definitiva = models.BooleanField(default=False)
    impresion_definitiva_sup = models.BooleanField(default=False)
    impresion_definitiva_inf = models.BooleanField(default=False)

    modelo = models.BooleanField(default=False)
    modelo_sup = models.BooleanField(default=False)
    modelo_inf = models.BooleanField(default=False)

    registro_mordida = models.BooleanField(default=False)
    protesis_a_reparar = models.BooleanField(default=False)

    material_otros = models.BooleanField(default=False)
    material_otros_texto = models.CharField(max_length=255, blank=True)

    indicaciones = models.TextField(blank=True)
    observaciones = models.TextField(blank=True)

    fecha_envio = models.DateField(null=True, blank=True)
    fecha_entrega_prometida = models.DateField(
        "Solicitado para",
        null=True,
        blank=True
    )
    hora_entrega_solicitada = models.TimeField(
        "Hora solicitada",
        null=True,
        blank=True
    )
    fecha_recepcion = models.DateField(null=True, blank=True)

    @property
    def resumen_trabajo(self):
        trabajos = []
        opciones = [
            (self.protesis_completa, "Prótesis completa"),
            (self.parcial_cromo or self.cromo, "Prótesis parcial cromo"),
            (self.parcial_acrilica or self.protesis_parcial, "Prótesis parcial acrílica"),
            (self.protesis_flexible, "Prótesis flexible"),
            (self.provisorio_placa, "Provisorio a placa"),
            (self.corona_unitaria or self.corona, "Corona unitaria"),
            (self.puente_fijo, "Puente fijo"),
            (self.jacket, "Jacket"),
            (self.perno_metalico, "Perno muñón"),
            (self.incrustacion, "Incrustación"),
            (self.provisorio_fijo, "Provisorio fijo"),
            (self.contencion, "Contención"),
            (self.placa_relajacion, "Placa neuromiorrelajante"),
            (self.reparacion, "Reparación"),
            (self.rebasado, "Rebase"),
            (self.agregado_diente, "Agregado de diente"),
            (self.agregado_gancho, "Agregado de gancho"),
        ]
        for marcado, nombre in opciones:
            if marcado:
                trabajos.append(nombre)
        return ", ".join(trabajos) if trabajos else "Orden de laboratorio"

    def __str__(self):
        return f"Orden #{self.id} - {self.protesis.paciente}"


class Inventory(models.Model):
    codigo = models.CharField(max_length=50, blank=True, null=True)
    nombre = models.CharField(max_length=255)
    categoria = models.CharField(max_length=100, blank=True, null=True)

    stock = models.IntegerField(default=0)
    stock_minimo = models.IntegerField(default=0)

    precio = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    proveedor = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    @property
    def valor_total(self):
        return self.stock * self.precio

    @property
    def semaforo(self):
        if self.stock <= self.stock_minimo:
            return "rojo"
        elif self.stock <= self.stock_minimo + 2:
            return "amarillo"
        return "verde"

    def __str__(self):
        return self.nombre

class InventoryMovement(models.Model):
    producto = models.ForeignKey(
        Inventory,
        on_delete=models.CASCADE,
        related_name="movimientos"
    )

    fecha = models.DateTimeField(auto_now_add=True)

    tipo = models.CharField(
        max_length=10,
        choices=[
            ("entrada", "Entrada"),
            ("salida", "Salida"),
        ]
    )

    cantidad = models.IntegerField(default=1)

    observacion = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    def __str__(self):
        return f"{self.producto.nombre} - {self.tipo} ({self.cantidad})"



class RayosX(models.Model):
    paciente = models.ForeignKey(
        Patient,
        on_delete=models.CASCADE,
        related_name="rayos_x"
    )
    imagen = models.ImageField(upload_to="rayos_x/")
    descripcion = models.CharField(max_length=255, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Rayos X - {self.paciente}"








class TratamientoGeisha(models.Model):
    importe = models.DecimalField("Importe final del tratamiento", max_digits=10, decimal_places=2, null=True, blank=True)
    ESTADOS = [("en_proceso", "En proceso"), ("terminado", "Terminado")]
    cita = models.ForeignKey(Appointment, on_delete=models.CASCADE, related_name="tratamientos_geisha")
    clave = models.CharField(max_length=40)
    nombre = models.CharField("Tratamiento", max_length=200)
    estado = models.CharField(max_length=12, choices=ESTADOS, default="en_proceso", db_index=True)
    fecha_finalizacion = models.DateField("Fecha de finalización", null=True, blank=True)

    class Meta:
        verbose_name = "Tratamiento de Geisha"
        verbose_name_plural = "Tratamientos de Geisha"
        ordering = ["-cita__fecha", "-cita__hora", "id"]
        constraints = [models.UniqueConstraint(fields=["cita", "clave"], name="tratamiento_geisha_cita_clave")]

    def __str__(self):
        return f"{self.cita.paciente} · {self.nombre} · {self.get_estado_display()}"


class CobroTratamientoGeisha(models.Model):
    tratamiento = models.ForeignKey(TratamientoGeisha, on_delete=models.PROTECT, related_name="cobros_asignados")
    cita = models.ForeignKey(Appointment, on_delete=models.PROTECT, related_name="asignaciones_geisha")
    monto = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tratamiento", "cita"], name="geisha_asignacion_unica"),
            models.CheckConstraint(condition=models.Q(monto__gt=0), name="geisha_asignacion_positiva"),
        ]

    def __str__(self):
        return f"Tratamiento #{self.tratamiento_id} · cita #{self.cita_id} · ${self.monto}"


class LiquidacionGeisha(models.Model):
    fecha = models.DateField(default=timezone.localdate)
    metodo = models.CharField(max_length=20, choices=[("efectivo", "Efectivo"), ("transferencia", "Transferencia")])
    referencia = models.CharField(max_length=200, blank=True)
    usuario = models.ForeignKey("auth.User", on_delete=models.PROTECT)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]

    def __str__(self):
        return f"Liquidación Geisha #{self.pk} · {self.fecha}"


class DetalleLiquidacionGeisha(models.Model):
    liquidacion = models.ForeignKey(LiquidacionGeisha, on_delete=models.PROTECT, related_name="detalles")
    tratamiento = models.OneToOneField(TratamientoGeisha, on_delete=models.PROTECT, related_name="comision_pagada")
    paciente = models.CharField(max_length=220)
    nombre = models.CharField(max_length=200)
    importe = models.DecimalField(max_digits=10, decimal_places=2)
    porcentaje = models.DecimalField(max_digits=5, decimal_places=2, default=30)
    comision = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.paciente} · {self.nombre} · ${self.comision}"


class BirthdayGreeting(models.Model):
    paciente = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="birthday_greetings")
    year = models.PositiveSmallIntegerField()
    marcado_por = models.ForeignKey("auth.User", null=True, on_delete=models.SET_NULL)
    marcado_el = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["paciente", "year"], name="unique_patient_birthday_year")]


class PatientCreditTransfer(models.Model):
    """Movimiento clínico interno: no representa un cobro ni una devolución."""
    origen = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="saldo_transferido")
    destino = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="saldo_recibido")
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    motivo = models.CharField(max_length=250)
    creado = models.DateTimeField(auto_now_add=True)
    usuario = models.CharField(max_length=150)
    solicitud = models.UUIDField(unique=True)

    class Meta:
        ordering = ["-creado", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(monto__gt=0), name="patient_transfer_positive"),
            models.CheckConstraint(condition=~models.Q(origen=models.F("destino")), name="patient_transfer_distinct"),
        ]

    def __str__(self):
        return f"{self.origen} → {self.destino}: ${self.monto}"


class LinkedReceipt(models.Model):
    presupuesto = models.ForeignKey('core.budget', on_delete=models.PROTECT)
    pago_id = models.PositiveBigIntegerField(unique=True)
    fecha = models.CharField(max_length=30)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    concepto = models.TextField()
    usuario = models.CharField(max_length=150)
    creado = models.DateTimeField(auto_now_add=True)


class Replacement(models.Model):
    item = models.OneToOneField('core.budgetitem', on_delete=models.PROTECT)
    origen = models.ForeignKey('core.appointment', on_delete=models.PROTECT, related_name='sustituciones_origen')
    destino = models.OneToOneField('core.appointment', on_delete=models.PROTECT)
    protesis = models.OneToOneField('core.prosthesis', on_delete=models.PROTECT, null=True, blank=True)
    bruto = models.DecimalField(max_digits=10, decimal_places=2)
    credito = models.DecimalField(max_digits=10, decimal_places=2)
    motivo = models.CharField(max_length=240)
    usuario = models.CharField(max_length=150)
    creado = models.DateTimeField(auto_now_add=True)


class LabPaymentMark(models.Model):
    fecha_pago = models.DateField(null=True, blank=True)
    laboratorio = models.CharField(max_length=120, blank=True, default="")
    costo = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    pendiente = models.BooleanField(default=False)

    protesis = models.ForeignKey(Prosthesis, on_delete=models.CASCADE, related_name="marcas_laboratorio")
    pagada = models.BooleanField()
    usuario = models.CharField(max_length=150)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
