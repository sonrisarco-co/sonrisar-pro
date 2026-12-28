from decimal import Decimal
from django.db import transaction
from django.db.models import Q
import json

from django import forms
from django.utils import timezone
from .models import (
    Patient,
    Appointment,
    AppointmentTreatment,
    TratamientoGeisha,
    Budget,
    Payment,
    Prosthesis,
    OrdenLaboratorio,
    ClinicalRecord,
    Inventory,   # ← ESTE ES EL MODELO CORRECTO DEL INVENTARIO
    InventoryMovement,
    RayosX,
    Procedure,


)

# -------------------------
# PACIENTES
# -------------------------

class PatientForm(forms.ModelForm):
    class Meta:
        model = Patient
        fields = [
            "nombre",
            "apellido",
            "ci",
            "fecha_nacimiento",
            "telefono",
            "email",
            "direccion",
        ]

        widgets = {
            "nombre": forms.TextInput(attrs={
                "class": "form-control"
            }),
            "apellido": forms.TextInput(attrs={
                "class": "form-control"
            }),
            "ci": forms.TextInput(attrs={
                "class": "form-control"
            }),
            "fecha_nacimiento": forms.DateInput(attrs={
                "class": "form-control",
                "type": "date"
            }),
            "telefono": forms.TextInput(attrs={
                "class": "form-control"
            }),
            "email": forms.EmailInput(attrs={
                "class": "form-control"
            }),
            "direccion": forms.TextInput(attrs={
                "class": "form-control"
            }),
        }



# -------------------------
# CITAS (AQUÍ SE AGREGA EL DATE Y TIME SELECTOR)
# -------------------------

class AppointmentForm(forms.ModelForm):
    paciente = forms.ModelChoiceField(
        queryset=Patient.objects.all().order_by("apellido", "nombre"),
        empty_label="Buscar paciente...",
        widget=forms.Select(attrs={
            "class": "form-select",
        })
    )

    MOTIVOS_NOMBRES = [
        "Valoración",
        "Limpieza",
        "Resina",
        "Carilla",
        "T.P.I",
        "Ajuste (ortodoncia)",
        "Segunda colocación + ajuste",
        "Segunda colocación",
        "Colocación nueva",
        "Provisorio",
        "Contenciones",
        "Placa NMR",
        "Control",
        "Corona",
        "Puente fijo",
        "Despegados",
        "Blanqueamiento",
        "Retiro de brackets",
        "Ajuste + limpieza",
        "Endodoncia",
        "Extracción",
        "Prótesis",
        "Urgencia",
    ]

    MOTIVOS = [(nombre, nombre) for nombre in MOTIVOS_NOMBRES]

    motivo = forms.CharField(
        required=False,
        widget=forms.HiddenInput()
    )

    procedimientos = forms.ModelMultipleChoiceField(
        queryset=Procedure.objects.all().order_by("nombre"),
        required=True,
        error_messages={
            "required": "Seleccioná al menos un motivo para la cita.",
        },
        widget=forms.CheckboxSelectMultiple(attrs={
            "class": "motivo-grid",
        })
    )

    desglosar_tratamientos = forms.BooleanField(required=False, label="Asignar profesionales e importes por tratamiento")

    class Meta:
        model = Appointment
        fields = [
            "paciente",
            "fecha",
            "hora",
            "duracion",
            "odontologo",
            "motivo",
            "procedimientos",
            "estado",
            "observaciones",
            "monto_total",
            "deuda_categoria",
        ]
        widgets = {
            "fecha": forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "type": "date",
                    "class": "form-control",
                }
            ),
            "hora": forms.TimeInput(
                format="%H:%M",
                attrs={
                    "type": "time",
                    "class": "form-control",
                }
            ),
            "deuda_categoria": forms.Select(attrs={"class": "form-select"}),
            "estado": forms.Select(attrs={"class": "form-select"}),
            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
            }),
            "monto_total": forms.NumberInput(attrs={
                "class": "form-control",
                "placeholder": "Opcional · definir al finalizar",
                "step": "0.01",
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["deuda_categoria"].required = False
        self.fields["duracion"].widget.attrs["class"] = "form-select"
        from .models import Odontologo
        disponibles = Odontologo.objects.filter(activo=True)
        if self.instance.pk:
            disponibles = Odontologo.objects.filter(
                Q(activo=True) | Q(pk=self.instance.odontologo_id)
            )
        self.fields["odontologo"].queryset = disponibles
        self.fields["odontologo"].empty_label = None
        self.fields["odontologo"].widget.attrs["class"] = "form-select"
        if not self.instance.pk and not self.is_bound:
            self.initial.setdefault("duracion", 30)
            self.initial["monto_total"] = None

        if self.instance and self.instance.pk and self.instance.paciente_id:
            self.fields["paciente"].initial = self.instance.paciente_id

        self.fields["paciente"].widget.attrs["data-initial"] = (
            self.instance.paciente_id if self.instance.pk else ""
        )

        # Mantiene Motivo principal y Procedimientos adicionales con
        # exactamente las mismas opciones, sin requerir migraciones.
        for nombre in self.MOTIVOS_NOMBRES:
            Procedure.objects.get_or_create(nombre=nombre)

        self.fields["procedimientos"].queryset = (
            Procedure.objects
            .filter(nombre__in=self.MOTIVOS_NOMBRES)
            .order_by("nombre")
        )

        if (
            not self.is_bound
            and self.instance
            and self.instance.pk
            and not self.instance.procedimientos.exists()
            and self.instance.motivo
        ):
            procedimiento = self.fields["procedimientos"].queryset.filter(
                nombre=self.instance.motivo
            ).first()
            if procedimiento:
                self.initial["procedimientos"] = [procedimiento.pk]

        self.fields["fecha"].input_formats = ["%Y-%m-%d"]
        self.fields["hora"].input_formats = ["%H:%M", "%H:%M:%S"]

        self.desglose_anterior = {
            d.procedimiento_id: d for d in self.instance.desglose_tratamientos.select_related("odontologo")
        } if self.instance.pk else {}
        if self.desglose_anterior:
            self.initial["desglosar_tratamientos"] = True
            disponibles = Odontologo.objects.filter(
                Q(activo=True) | Q(pk=self.instance.odontologo_id) |
                Q(pk__in=[d.odontologo_id for d in self.desglose_anterior.values()])
            )
        self.desglose_filas = []
        principal = self.initial.get("odontologo", self.instance.odontologo_id)
        for procedimiento in self.fields["procedimientos"].queryset:
            profesional = f"profesional_{procedimiento.pk}"
            importe = f"importe_{procedimiento.pk}"
            anterior = self.desglose_anterior.get(procedimiento.pk)
            self.fields[profesional] = forms.ModelChoiceField(
                queryset=disponibles, required=False, empty_label=None,
                initial=anterior.odontologo_id if anterior else principal,
                widget=forms.Select(attrs={"class": "form-select form-select-sm", "data-profesional": ""}),
                label=f"Profesional de {procedimiento.nombre}",
            )
            self.fields[importe] = forms.DecimalField(
                required=False, min_value=0, max_digits=10, decimal_places=2,
                initial=anterior.importe if anterior else None,
                widget=forms.NumberInput(attrs={"class": "form-control form-control-sm", "step": "0.01", "min": "0", "data-importe": "", "placeholder": "Por definir"}),
                label=f"Importe de {procedimiento.nombre}",
            )
            self.desglose_filas.append({
                "id": procedimiento.pk, "nombre": procedimiento.nombre,
                "profesional": self[profesional], "importe": self[importe],
                "guardado": bool(anterior),
            })


    def clean(self):
        cleaned_data = super().clean()
        cleaned_data["deuda_categoria"] = (
            cleaned_data.get("deuda_categoria") or self.instance.deuda_categoria or "auto"
        )
        motivos_seleccionados = cleaned_data.get("procedimientos")

        # Conserva un motivo de referencia para colores y pantallas antiguas;
        # la relación de procedimientos guarda la selección completa.
        if motivos_seleccionados:
            cleaned_data["motivo"] = motivos_seleccionados[0].nombre

        self.desglose_nuevo = {}
        if cleaned_data.get("desglosar_tratamientos") and motivos_seleccionados:
            for procedimiento in motivos_seleccionados:
                pk = procedimiento.pk
                profesional = cleaned_data.get(f"profesional_{pk}")
                importe = cleaned_data.get(f"importe_{pk}")
                if profesional is None:
                    self.add_error(f"profesional_{pk}", "Seleccioná un profesional.")
                if profesional is not None:
                    self.desglose_nuevo[pk] = (profesional, importe)
            if len(self.desglose_nuevo) == len(motivos_seleccionados):
                importes = [i for _, i in self.desglose_nuevo.values() if i is not None]
                total = sum(importes, Decimal("0"))
                if total > Decimal("99999999.99"):
                    self.add_error("monto_total", "El total supera el máximo permitido.")
                else:
                    cleaned_data["monto_total"] = total if importes else None

        if self.desglose_anterior and motivos_seleccionados is not None:
            cambiadas = {d.pk for pk, d in self.desglose_anterior.items()
                         if pk not in self.desglose_nuevo or
                         self.desglose_nuevo[pk][0].pk != d.odontologo_id}
            precios_cambiados = {d.pk for pk, d in self.desglose_anterior.items()
                                 if pk in self.desglose_nuevo and d.importe != self.desglose_nuevo[pk][1]}
            sin_definir = {d.pk for pk, d in self.desglose_anterior.items()
                           if pk in self.desglose_nuevo and d.importe is not None and self.desglose_nuevo[pk][1] is None}
            if cambiadas or precios_cambiados:
                from .views import _obtener_pagos_cobros_citas_bulk
                resumen = _obtener_pagos_cobros_citas_bulk([self.instance.pk])
                if resumen is None or self.instance.pk not in resumen:
                    self.add_error(None, "No se pudo verificar Cobros. Volvé a intentar antes de reasignar tratamientos.")
                elif any(str(p.get("tratamiento_cita_id")) in {str(pk) for pk in cambiadas | precios_cambiados}
                         for p in resumen[self.instance.pk].get("pagos", [])):
                    self.add_error(None, "Un tratamiento tiene pagos individuales registrados. Revisá esos cobros antes de cambiar su importe, quitarlo o reasignarlo.")
                elif sin_definir and Decimal(resumen[self.instance.pk].get("total_pagado", "0")) > 0:
                    self.add_error(None, "Hay cobros en la cita. No se puede volver a dejar un importe pendiente.")

        # Nunca reasignar ni alterar automáticamente una comisión/asignación registrada.
        if self.instance.pk and motivos_seleccionados is not None:
            principal = cleaned_data.get("odontologo")
            claves = {f"procedimiento:{pk}": importe for pk, (profesional, importe)
                      in self.desglose_nuevo.items() if profesional.codigo == "geisha"}
            if not cleaned_data.get("desglosar_tratamientos") and principal and principal.codigo == "geisha":
                claves = {f"procedimiento:{p.pk}": None for p in motivos_seleccionados}
            registros = TratamientoGeisha.objects.filter(cita=self.instance).filter(
                Q(cobros_asignados__isnull=False) | Q(comision_pagada__isnull=False)
            ).distinct()
            for registro in registros:
                if (registro.clave not in claves or
                    (self.desglose_nuevo and claves[registro.clave] != registro.importe) or
                    (self.desglose_anterior and not self.desglose_nuevo) or
                    (cleaned_data.get("paciente") and cleaned_data["paciente"].pk != self.instance.paciente_id)):
                    self.add_error(None, "Hay un tratamiento de Geisha con cobros asignados o comisión pagada. No se puede modificar su profesional, paciente ni importe.")
                    break
        return cleaned_data

    @transaction.atomic
    def save(self, commit=True):
        self.instance._omitir_sincronizacion_tratamientos = True
        return super().save(commit=commit)

    def _save_m2m(self):
        super()._save_m2m()
        filas = AppointmentTreatment.objects.filter(cita=self.instance)
        filas.exclude(procedimiento_id__in=self.desglose_nuevo).delete()
        for pk, (profesional, importe) in self.desglose_nuevo.items():
            filas.update_or_create(cita=self.instance, procedimiento_id=pk,
                                   defaults={"odontologo": profesional, "importe": importe})
        self.instance._omitir_sincronizacion_tratamientos = False
        from .tratamientos import sincronizar_tratamientos
        sincronizar_tratamientos(self.instance.pk)




# -------------------------
# PRESUPUESTOS
# -------------------------
class BudgetForm(forms.ModelForm):
    class Meta:
        model = Budget
        fields = ["paciente", "diagnostico", "observaciones"]

        widgets = {
            "paciente": forms.Select(attrs={"class": "form-control"}),
            "diagnostico": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "observaciones": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }


from .models import BudgetPayment


class BudgetPaymentForm(forms.ModelForm):
    class Meta:
        model = BudgetPayment
        fields = ["monto", "metodo_pago", "tipo", "observacion"]
        widgets = {
            "monto": forms.NumberInput(attrs={
                "class": "form-control",
                "step": "0.01",
                "placeholder": "Monto"
            }),
            "metodo_pago": forms.Select(attrs={
                "class": "form-control"
            }),
            "tipo": forms.Select(attrs={
                "class": "form-control"
            }),
            "observacion": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Observación"
            }),
        }


# -------------------------
# PAGOS
# -------------------------
class PaymentForm(forms.ModelForm):
    class Meta:
        model = Payment
        exclude = ("fecha",)   # ❗ Campo que NO se puede editar
        widgets = {
            "paciente": forms.Select(attrs={"class": "form-control"}),
            "presupuesto": forms.Select(attrs={"class": "form-control"}),
            "monto": forms.NumberInput(attrs={"class": "form-control"}),
            "metodo": forms.Select(attrs={"class": "form-control"}),
            "fecha": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
        }

# -------------------------
# INVENTARIO
# -------------------------

class InventoryForm(forms.ModelForm):
    class Meta:
        model = Inventory
        fields = ["codigo", "nombre", "categoria", "proveedor", "stock", "stock_minimo", "precio"]
        widgets = {
            "codigo": forms.TextInput(attrs={"class": "form-control"}),
            "nombre": forms.TextInput(attrs={"class": "form-control"}),
            "categoria": forms.TextInput(attrs={"class": "form-control"}),
            "proveedor": forms.TextInput(attrs={"class": "form-control"}),
            "stock": forms.NumberInput(attrs={"class": "form-control"}),
            "stock_minimo": forms.NumberInput(attrs={"class": "form-control"}),
            "precio": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
        }


class InventoryMovementForm(forms.ModelForm):
    class Meta:
        model = InventoryMovement
        fields = ["producto", "tipo", "cantidad", "observacion"]
        widgets = {
            "producto": forms.Select(attrs={
                "class": "form-select"
            }),
            "tipo": forms.Select(attrs={
                "class": "form-select"
            }),
            "cantidad": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "1",
                "placeholder": "Cantidad"
            }),
            "observacion": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ej: Compra Impodent, ajuste de inventario, uso clínico..."
            }),
        }

    def clean_cantidad(self):
        cantidad = self.cleaned_data.get("cantidad")

        if cantidad is None or cantidad <= 0:
            raise forms.ValidationError("La cantidad debe ser mayor a cero.")

        return cantidad



# -------------------------
# HISTORIA CLÍNICA
# -------------------------

class ClinicalRecordForm(forms.ModelForm):
    class Meta:
        model = ClinicalRecord

        fields = [
            "fecha",

            # 1 🩺 ANTECEDENTES
            "diabetes",
            "hta",
            "cardiopatia",
            "ninguno",
            "otros_antecedentes",
            "medicacion_actual",
            "alergias",
            "cirugias_previas",

            # 2 📝 MOTIVO
            "motivo",

            # 3 🔍 DIAGNÓSTICO
            "diagnostico",

            # 4 📈 PRONÓSTICO
            "pronostico",

            # 5 🛠️ PLAN DE TRATAMIENTO
            "tratamiento",

            # 6 ✍️ CONSENTIMIENTO
            "consentimiento_explicado",
            "consentimiento_aceptado",
            "consentimiento_firma",

            # 8 📋 EVOLUCIÓN
            "evolucion",
        ]

        widgets = {
            "fecha": forms.DateInput(format="%Y-%m-%d", attrs={
                "class": "form-control",
                "type": "date",
            }),

            "motivo": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Motivo de consulta"
            }),

            "diagnostico": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Diagnóstico clínico"
            }),

            "tratamiento": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 5,
                "placeholder": "Plan de tratamiento"
            }),

            "evolucion": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 5,
                "placeholder": "Evolución clínica"
            }),

            "otros_antecedentes": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Otros antecedentes"
            }),

            "medicacion_actual": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Medicación actual"
            }),

            "alergias": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Alergias"
            }),

            "cirugias_previas": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "Cirugías previas"
            }),

            "pronostico": forms.Select(attrs={
                "class": "form-select"
            }),

            "diabetes": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "hta": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "cardiopatia": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "ninguno": forms.CheckboxInput(attrs={"class": "form-check-input"}),

            "consentimiento_explicado": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "consentimiento_aceptado": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "consentimiento_firma": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        

    def clean_fecha(self):
        fecha = self.cleaned_data["fecha"]
        if fecha > timezone.localdate():
            raise forms.ValidationError("La fecha de la historia clínica no puede ser futura.")
        return fecha


class RayosXForm(forms.ModelForm):
    class Meta:
        model = RayosX
        fields = ["imagen", "descripcion"]




# 🦷 FORMULARIO DE PRÓTESIS

class ProsthesisForm(forms.ModelForm):
    TRABAJOS_POR_TIPO = {
        "removible": [
            ("protesis_completa", "Prótesis completa"),
            ("parcial_cromo", "Prótesis parcial cromo"),
            ("parcial_acrilica", "Prótesis parcial acrílica"),
            ("protesis_flexible", "Prótesis flexible"),
            ("provisorio_placa", "Provisorio a placa"),
        ],
        "fija": [
            ("corona_unitaria", "Corona unitaria"),
            ("puente_fijo", "Puente fijo"),
            ("jacket", "Jacket"),
            ("perno_munon", "Perno muñón"),
            ("incrustacion", "Incrustación"),
            ("provisorio_fijo", "Provisorio fijo"),
        ],
        "ortodoncia": [
            ("contencion", "Contención"),
            ("placa_neuromiorrelajante", "Placa neuromiorrelajante"),
        ],
        "reparacion": [
            ("reparacion", "Reparación"),
            ("rebase", "Rebase"),
            ("agregado_diente", "Agregado de diente"),
            ("agregado_gancho", "Agregado de gancho"),
        ],
        "otro": [
            ("otro", "Otro trabajo"),
        ],
    }

    trabajo = forms.ChoiceField(
        label="Trabajo principal",
        required=True,
        choices=[("", "Primero seleccioná el tipo de prótesis")],
        widget=forms.Select(attrs={
            "class": "form-select",
            "data-current": "",
        }),
    )

    arcada_principal = forms.ChoiceField(
        label="Arcada",
        required=False,
        choices=[
            ("", "No especificar"),
            ("superior", "Superior"),
            ("inferior", "Inferior"),
            ("ambas", "Ambas"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    trabajos_adicionales = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )

    class Meta:
        model = Prosthesis
        fields = [
            "paciente",
            "tipo_protesis",
            "trabajo",
            "color",
            "fecha_inicio",
            "monto_total",
            "estado",
            "fecha_retorno",
            "observaciones",
        ]

        widgets = {
            "paciente": forms.Select(attrs={
                "class": "form-select paciente-search",
            }),
            "tipo_protesis": forms.Select(attrs={
                "class": "form-select",
            }),
            "color": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Ej.: A2, A3, B1...",
            }),
            "fecha_inicio": forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "class": "form-control",
                    "type": "date",
                },
            ),
            "monto_total": forms.NumberInput(attrs={
                "class": "form-control",
                "step": "0.01",
                "min": "0",
                "placeholder": "Monto total de la prótesis",
            }),
            "estado": forms.Select(attrs={
                "class": "form-select",
            }),
            "fecha_retorno": forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "class": "form-control",
                    "type": "date",
                },
            ),
            "observaciones": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Indicaciones, detalles o información importante del trabajo...",
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["paciente"].queryset = Patient.objects.all().order_by(
            "apellido",
            "nombre",
        )

        tipo = ""
        if self.is_bound:
            tipo = (self.data.get("tipo_protesis") or "").strip()
        elif self.instance and self.instance.pk:
            tipo = (self.instance.tipo_protesis or "").strip()
        else:
            tipo = (
                self.initial.get("tipo_protesis")
                or self.fields["tipo_protesis"].initial
                or ""
            )

        trabajo_actual = ""
        if self.is_bound:
            trabajo_actual = (self.data.get("trabajo") or "").strip()
        elif self.instance and self.instance.pk:
            trabajo_actual = (self.instance.trabajo or "").strip()
        else:
            trabajo_actual = (self.initial.get("trabajo") or "").strip()

        opciones = list(self.TRABAJOS_POR_TIPO.get(tipo, []))

        # Conserva trabajos históricos aunque no estén en la lista nueva.
        valores_disponibles = {valor for valor, _ in opciones}
        if trabajo_actual and trabajo_actual not in valores_disponibles:
            opciones.append((trabajo_actual, trabajo_actual))

        if opciones:
            self.fields["trabajo"].choices = [
                ("", "Seleccionar trabajo principal"),
                *opciones,
            ]
        else:
            self.fields["trabajo"].choices = [
                ("", "Primero seleccioná el tipo de prótesis"),
            ]

        self.fields["trabajo"].widget.attrs["data-current"] = trabajo_actual

        trabajos = self.instance.trabajos_unificados if self.instance and self.instance.pk else []
        if trabajos:
            principal = trabajos[0]
            self.initial["arcada_principal"] = principal.get("arcada", "")
            self.initial["trabajos_adicionales"] = json.dumps(trabajos[1:])
        else:
            self.initial["trabajos_adicionales"] = "[]"

        self.fields["fecha_inicio"].input_formats = ["%Y-%m-%d"]
        self.fields["fecha_retorno"].input_formats = ["%Y-%m-%d"]

    def clean(self):
        cleaned_data = super().clean()
        tipo = cleaned_data.get("tipo_protesis")
        trabajo = cleaned_data.get("trabajo")

        if not tipo or not trabajo:
            return cleaned_data

        opciones_validas = {
            valor for valor, _ in self.TRABAJOS_POR_TIPO.get(tipo, [])
        }

        # En edición se permite conservar un valor histórico ya guardado.
        trabajo_historico = ""
        if self.instance and self.instance.pk:
            trabajo_historico = (self.instance.trabajo or "").strip()

        if trabajo not in opciones_validas and trabajo != trabajo_historico:
            self.add_error(
                "trabajo",
                "El trabajo seleccionado no corresponde al tipo de prótesis.",
            )

        adicionales_raw = cleaned_data.get("trabajos_adicionales") or "[]"
        try:
            adicionales = json.loads(adicionales_raw)
        except (TypeError, json.JSONDecodeError):
            self.add_error("trabajos_adicionales", "Los trabajos adicionales no son válidos.")
            return cleaned_data

        if not isinstance(adicionales, list):
            self.add_error("trabajos_adicionales", "Los trabajos adicionales no son válidos.")
            return cleaned_data

        trabajos_unificados = [{
            "tipo": tipo,
            "trabajo": trabajo,
            "arcada": cleaned_data.get("arcada_principal") or "",
        }]
        for adicional in adicionales:
            if not isinstance(adicional, dict):
                self.add_error("trabajos_adicionales", "Hay un trabajo adicional inválido.")
                continue
            tipo_adicional = (adicional.get("tipo") or "").strip()
            trabajo_adicional = (adicional.get("trabajo") or "").strip()
            arcada_adicional = (adicional.get("arcada") or "").strip()
            if tipo_adicional not in self.TRABAJOS_POR_TIPO:
                self.add_error("trabajos_adicionales", "El tipo de un trabajo adicional no es válido.")
                continue
            opciones = {valor for valor, _ in self.TRABAJOS_POR_TIPO[tipo_adicional]}
            if trabajo_adicional not in opciones:
                self.add_error("trabajos_adicionales", "El trabajo adicional no corresponde al tipo elegido.")
                continue
            if arcada_adicional not in {"", "superior", "inferior", "ambas"}:
                self.add_error("trabajos_adicionales", "La arcada de un trabajo adicional no es válida.")
                continue
            trabajos_unificados.append({
                "tipo": tipo_adicional,
                "trabajo": trabajo_adicional,
                "arcada": arcada_adicional,
            })

        cleaned_data["trabajos_unificados"] = trabajos_unificados
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.trabajos_unificados = self.cleaned_data.get("trabajos_unificados", [])
        if commit:
            instance.save()
            self.save_m2m()
        return instance


# -------------------------
# ORDEN DE LABORATORIO
# -------------------------

class OrdenLaboratorioForm(forms.ModelForm):
    class Meta:
        model = OrdenLaboratorio
        exclude = (
            "protesis",
            "fecha",
            # Campos antiguos que se conservan solo por compatibilidad.
            "protesis_completa_sup", "protesis_completa_inf",
            "protesis_parcial", "protesis_parcial_sup", "protesis_parcial_inf",
            "protesis_flexible_sup", "protesis_flexible_inf",
            "cromo", "cromo_sup", "cromo_inf",
            "provisorio_placa_sup", "provisorio_placa_inf",
            "cubeta_individual", "placa_articular", "enfilado", "terminacion",
            "removible_otros", "removible_otros_texto",
            "corona",
            "contencion_sup", "contencion_inf",
            "placa_relajacion_sup", "placa_relajacion_inf",
            "ortodoncia_otros", "ortodoncia_otros_texto",
            "impresion_inicial", "impresion_inicial_sup", "impresion_inicial_inf",
            "impresion_definitiva_sup", "impresion_definitiva_inf",
            "modelo", "modelo_sup", "modelo_inf",
            "material_otros", "material_otros_texto",
        )

        widgets = {
            "estado": forms.Select(attrs={"class": "form-select"}),
            "arcada": forms.Select(attrs={"class": "form-select"}),
            "piezas_removible": forms.TextInput(attrs={"class": "form-control", "placeholder": "Ej.: 11, 12, 21"}),
            "piezas_fija": forms.TextInput(attrs={"class": "form-control", "placeholder": "Ej.: 24-26"}),
            "odontologo": forms.TextInput(attrs={"class": "form-control"}),
            "indicaciones": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "observaciones": forms.Textarea(attrs={"class": "form-control", "rows": 5}),
            "fecha_envio": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"class": "form-control", "type": "date"}
            ),
            "fecha_entrega_prometida": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"class": "form-control", "type": "date"}
            ),
            "hora_entrega_solicitada": forms.TimeInput(
                format="%H:%M",
                attrs={
                    "class": "form-control",
                    "type": "time",
                    "step": "900",
                },
            ),
            "fecha_recepcion": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"class": "form-control", "type": "date"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.update({"class": "form-check-input"})

        for nombre_fecha in [
            "fecha_envio",
            "fecha_entrega_prometida",
            "fecha_recepcion",
        ]:
            if nombre_fecha in self.fields:
                self.fields[nombre_fecha].input_formats = ["%Y-%m-%d"]

        if "hora_entrega_solicitada" in self.fields:
            self.fields["hora_entrega_solicitada"].input_formats = [
                "%H:%M",
                "%H:%M:%S",
            ]

    def clean(self):
        cleaned = super().clean()
        trabajo_marcado = any(
            cleaned.get(nombre)
            for nombre in [
                "protesis_completa", "parcial_cromo", "parcial_acrilica",
                "protesis_flexible", "provisorio_placa", "reparacion",
                "rebasado", "agregado_diente", "agregado_gancho",
                "corona_unitaria", "puente_fijo", "jacket", "perno_metalico",
                "incrustacion", "provisorio_fijo", "contencion",
                "placa_relajacion",
            ]
        )
        if not trabajo_marcado:
            raise forms.ValidationError("Seleccioná al menos un trabajo solicitado.")
        return cleaned

