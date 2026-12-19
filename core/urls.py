from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from core import views
from core.views import budget_print
from core.views import protesis_print
from . import views




from . import views_tratamientos, comisiones_geisha, birthdays, debt_views

from . import reconciliation, agenda_links, lab_payments, prosthesis_balances

urlpatterns = [
    path("protesis/importes/<int:patient_id>/", agenda_links.prices, name="prosthesis_prices"),
    path("pacientes/<int:id>/conciliar/", reconciliation.reconcile, name="reconcile"),
    path("pacientes/cumpleanos/", birthdays.birthdays, name="birthdays"),
    path("pacientes/cumpleanos/<int:id>/saludado/", birthdays.mark_greeting, name="birthday_mark"),
    path("comisiones-geisha/", comisiones_geisha.comisiones, name="comisiones_geisha"),
    path("comisiones-geisha/<int:id>/", comisiones_geisha.detalle, name="comision_geisha_detalle"),
    path("comisiones-geisha/liquidar/", comisiones_geisha.liquidar, name="comisiones_geisha_liquidar"),
    path("comisiones-geisha/liquidaciones/<int:id>/", comisiones_geisha.comprobante, name="liquidacion_geisha"),
    path("tratamientos-geisha/", views_tratamientos.tratamientos_geisha, name="tratamientos_geisha"),
    path("tratamientos-geisha/<int:id>/estado/", views_tratamientos.tratamiento_geisha_estado, name="tratamiento_geisha_estado"),

    # =====================
    # HOME
    # =====================
    path("", views.home, name="home"),
    path('descargar-backup/', views.descargar_backup),


    # =====================
    # PACIENTES
    # =====================
    path("agenda/buscar-pacientes/", views.agenda_patient_search, name="agenda_patient_search"),
    path("pacientes/", views.patient_list, name="patient_list"),
    path("pacientes/nuevo/", views.patient_new, name="patient_new"),
    path("pacientes/<int:id>/", views.patient_detail, name="patient_detail"),
    path("pacientes/<int:id>/transferir-saldo/", views.patient_credit_transfer, name="patient_credit_transfer"),
    path("pacientes/<int:id>/finanzas/", views.patient_finances, name="patient_finances"),
    path("pacientes/editar/<int:id>/", views.patient_edit, name="patient_edit"),
    path("pacientes/eliminar/<int:id>/", views.patient_delete, name="patient_delete"),
    path("paciente/<int:patient_id>/citas/", views.patient_appointments, name="patient_appointments"),
    path("paciente/<int:patient_id>/presupuestos/", views.patient_budgets, name="patient_budgets"),
    path("pacientes/quick-new/", views.patient_quick_new, name="patient_quick_new"),
    path("pacientes/inactivos/", views.pacientes_inactivos, name="pacientes_inactivos"),
    path(
        "pacientes/<int:patient_id>/odontograma/",
        views.odontograma_paciente,
        name="odontograma_paciente"
    ),
    path(
        "pacientes/<int:patient_id>/odontograma-profesional/",
        views.odontograma_profesional,
        name="odontograma_profesional"
    ),


    

    # =====================
    # 📅 CITAS / AGENDA
    # =====================

    path("agenda/", views.agenda_hoy, name="agenda"),
    path("agenda/agenda-pro/", views.agenda_pro, name="agenda_pro"),
    path("agenda/bloquear-dia/", views.bloquear_dia, name="bloquear_dia"),
    path("agenda/desbloquear-dia/", views.desbloquear_dia, name="desbloquear_dia"),
    path("agenda/bloquear-horario/", views.bloquear_horario, name="bloquear_horario"),
    path("agenda/desbloquear-horario/", views.desbloquear_horario, name="desbloquear_horario"),
    path("agenda/semana/", views.agenda_week, name="agenda_week"),
    path("agenda/mensual/", views.agenda_month, name="agenda_month"),

    path(
        "agenda/dia/<int:day>/<int:month>/<int:year>/",
        views.agenda_day,
        name="agenda_day"
    ),

    path(
        "agenda/dia/<int:day>/<int:month>/<int:year>/cobro-agrupado/",
        views.cobros_agrupado_desde_agenda,
        name="cobros_agrupado_desde_agenda",
    ),

    path("agenda/calendario/", views.agenda_mensual_calendario, name="agenda_calendar"),

    path(
        "agenda/horarios/<int:year>/<int:month>/<int:day>/",
        views.agenda_horarios_dia,
        name="agenda_horarios_dia",
    ),

    path("agenda/nueva/", views.appointment_new, name="appointment_new"),
    path("agenda/editar/<int:id>/", views.appointment_edit, name="appointment_edit"),
    path("agenda/confirmar/<int:id>/", views.appointment_confirm, name="appointment_confirm"),
    path("agenda/no-asistio/<int:id>/", views.appointment_no_show, name="appointment_no_show"),
    path("agenda/cancelar/<int:id>/", views.appointment_cancel, name="appointment_cancel"),
    path("agenda/asistio/<int:id>/", views.appointment_attended, name="appointment_attended"),
    path("agenda/monto/<int:id>/", views.appointment_update_amount, name="appointment_update_amount"),
    path("agenda/eliminar/<int:id>/", views.appointment_delete, name="appointment_delete"),
    path(
        "agenda/cobrar/<int:appointment_id>/",
        views.cobros_nuevo_desde_cita,
        name="cobros_nuevo_desde_cita"
    ),
    path(
        "pacientes/<int:patient_id>/cobrar/",
        views.cobros_nuevo_desde_paciente,
        name="cobros_nuevo_desde_paciente"
    ),

    path("agenda/mover/<int:id>/", views.appointment_move_time, name="appointment_move_time"),

    # 📝 RECORDATORIOS DE AGENDA
    path("agenda/recordatorios/nuevo/", views.agenda_reminder_create, name="agenda_reminder_create"),
    path("agenda/recordatorios/<int:id>/editar/", views.agenda_reminder_edit, name="agenda_reminder_edit"),
    path("agenda/recordatorios/<int:id>/realizado/", views.agenda_reminder_toggle, name="agenda_reminder_toggle"),
    path("agenda/recordatorios/<int:id>/eliminar/", views.agenda_reminder_delete, name="agenda_reminder_delete"),

    # NUEVO: pacientes deudores
    path("deudores/", views.deudores_general, name="deudores_general"),
    path("deudores/<int:patient_id>/sesiones/", debt_views.sesiones_deudor, name="deudor_sesiones"),
    path("deudores/<int:patient_id>/archivar/", views.deudor_archivar, name="deudor_archivar"),
    path("deudores/<int:patient_id>/restaurar/", views.deudor_restaurar, name="deudor_restaurar"),



    
    # =========================
    # HISTORIA CLÍNICA
    # =========================

    path("historia/", views.clinical_record_search, name="clinical_record_search"),

    path(
        "historia/registros/<int:patient_id>/",
        views.clinical_records_list,
        name="clinical_records_list",
    ),

    path(
        "historia/abrir/<int:patient_id>/",
        views.abrir_historia_desde_cita,
        name="abrir_historia_desde_cita",
    ),

    path(
        "historia/abrir-desde-cita/<int:patient_id>/<int:appointment_id>/",
        views.clinical_record_open_from_appointment,
        name="clinical_record_open_from_appointment",
    ),

    path(
        "historia/registro/nuevo/<int:patient_id>/",
        views.clinical_record_new,
        name="clinical_record_new",
    ),

    path(
        "historia/avisos/nuevo/<int:patient_id>/",
        views.clinical_alert_create,
        name="clinical_alert_create",
    ),
    path(
        "historia/avisos/<int:alert_id>/realizado/",
        views.clinical_alert_done,
        name="clinical_alert_done",
    ),
    path(
        "historia/avisos/<int:alert_id>/eliminar/",
        views.clinical_alert_delete,
        name="clinical_alert_delete",
    ),

    path(
        "historia/registro/<int:registro_id>/",
        views.clinical_record_detail,
        name="clinical_record_detail",
    ),

    path(
        "historia/registro/editar/<int:registro_id>/",
        views.clinical_record_edit,
        name="clinical_record_edit",
    ),

    path(
        "historia/registro/eliminar/<int:registro_id>/",
        views.clinical_record_delete,
        name="clinical_record_delete",
    ),

    path("dashboard-asistencia/", views.dashboard_asistencia, name="dashboard_asistencia"),
    path("estadisticas/", views.estadisticas, name="estadisticas"),



    # =====================
    # PRESUPUESTOS
    # =====================
    path("presupuestos/", views.budgets_list, name="budgets_list"),
    path("presupuestos/nuevo/<int:paciente_id>/", views.budget_new, name="budget_new"),
    path("presupuestos/editar/<int:id>/", views.budget_edit, name="budget_edit"),
    path("budgets/<int:id>/delete/", views.budget_delete, name="budget_delete"),
    path("presupuestos/pdf/<int:id>/", views.budget_print, name="budget_print"),
    path("budgets/<int:id>/", views.budget_detail, name="budget_detail"),
    path("budgets/<int:id>/add-payment/", views.budget_add_payment, name="budget_add_payment"),
    path("budgets/<int:id>/add-adjustment/", views.budget_add_adjustment, name="budget_add_adjustment"),
    path("budgets/<int:id>/transfer-credit/", views.budget_transfer_credit, name="budget_transfer_credit"),
    path("budgets/<int:id>/change-status/", views.budget_change_status, name="budget_change_status"),
    path("budget-payments/<int:payment_id>/receipt/", views.budget_payment_receipt, name="budget_payment_receipt"),
    path("budget-payments/<int:payment_id>/delete/", views.budget_payment_delete, name="budget_payment_delete"),


    # =====================
    # PAGOS
    # =====================
    path("pagos/", views.payments_list, name="payments_list"),
    path(
        "confirmar-pago-desde-cobros/",
        views.confirmar_pago_desde_cobros,
        name="confirmar_pago_desde_cobros",
    ),

    # =====================
    # WHATSAPP recordatorios
    # =====================
    path("whatsapp/", views.whatsapp_reminders, name="whatsapp_reminders"),
    path("whatsapp/iniciar/", views.iniciar_recordatorios_manana, name="iniciar_recordatorios_manana"),
    path("whatsapp/iniciar-72h/", views.iniciar_recordatorios_72h, name="iniciar_recordatorios_72h"),
    path("whatsapp/siguiente/", views.siguiente_recordatorio, name="siguiente_recordatorio"),
    path("whatsapp/confirmar/", views.confirmar_envio, name="confirmar_envio"),
    path("whatsapp/enviar/<int:id>/", views.cita_recordatorio, name="cita_recordatorio"),
    path("whatsapp/paciente/<int:id>/", views.whatsapp_paciente, name="whatsapp_paciente"),
    path("test-whatsapp/", views.test_whatsapp, name="test_whatsapp"),

    # =====================
    # RAYOS X
    # =====================
    path(
        "pacientes/<int:paciente_id>/rayos-x/",
        views.rayos_x_list,
        name="rayos_x_list",
    ),

    path(
        "pacientes/<int:paciente_id>/rayos-x/nuevo/",
        views.rayos_x_new,
        name="rayos_x_new",
    ),

    path(
        "rayos-x/<int:rx_id>/",
        views.rayos_x_detail,
        name="rayos_x_detail",
    ),

    path(
        "rayos-x/eliminar/<int:rx_id>/",
        views.rayos_x_delete,
        name="rayos_x_delete",
    ),


    # ======================
    # INVENTARIO
    # ======================
    path("inventario/", views.inventory_list, name="inventory_list"),
    path("inventario/nuevo/", views.inventory_new, name="inventory_new"),
    path("inventario/editar/<int:pk>/", views.inventory_edit, name="inventory_edit"),
    path("inventario/eliminar/<int:pk>/", views.inventory_delete, name="inventory_delete"),
    path("inventario/stock/<int:pk>/<str:action>/", views.inventory_adjust_stock, name="inventory_adjust_stock"),
    path("inventario/<int:pk>/historial/", views.inventory_history, name="inventory_history"),
    path("inventario/lista-compras/", views.inventory_shopping_list, name="inventory_shopping_list"),
    path("inventario/movimiento/", views.inventory_movement_new, name="inventory_movement_new"),
    
    # =====================
    # PRÓTESIS
    # =====================

    path("protesis/informe-laboratorio/", lab_payments.report, name="lab_report"),
    path("protesis/<int:id>/pago-laboratorio/", lab_payments.mark_lab, name="mark_lab"),
    path("protesis/saldos/", prosthesis_balances.balances, name="prosthesis_balances"),
    path("protesis/", views.protesis_list, name="protesis_list"),
    path("protesis/informe-activas/", views.protesis_activas_informe, name="protesis_activas_informe"),
    path("protesis/<int:id>/cambiar-estado/", views.protesis_cambiar_estado, name="protesis_cambiar_estado"),
    path("protesis/<int:id>/cambiar-etapa/", views.protesis_cambiar_etapa, name="protesis_cambiar_etapa"),
    path("protesis/nueva/", views.protesis_new, name="protesis_new"),
    path("protesis/editar/<int:id>/", views.protesis_edit, name="protesis_edit"),
    path("protesis/eliminar/<int:id>/", views.protesis_delete, name="protesis_delete"),
    path("protesis/ver/<int:id>/", views.protesis_detail, name="protesis_detail"),
    path("protesis/pdf/<int:id>/", views.protesis_print, name="protesis_print"),
    path(
        "protesis/<int:protesis_id>/cobrar/",
        views.cobros_nuevo_desde_protesis,
        name="cobros_nuevo_desde_protesis"
    ),
    path(
        "protesis/<int:protesis_id>/orden-laboratorio/nueva/",
        views.orden_laboratorio_nueva,
        name="orden_laboratorio_nueva"
    ),
    path(
        "orden-laboratorio/<int:orden_id>/",
        views.orden_laboratorio_detalle,
        name="orden_laboratorio_detalle"
    ),

    path(
        "orden-laboratorio/<int:orden_id>/editar/",
        views.orden_laboratorio_editar,
        name="orden_laboratorio_editar"
    ),

    path(
        "orden-laboratorio/<int:orden_id>/pdf/",
        views.orden_laboratorio_print,
        name="orden_laboratorio_print"
    ),

    path("api/", include("core.api.urls")),

]

# =====================
# ARCHIVOS MEDIA
# =====================
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
