"""Normalización de números de contacto para los enlaces manuales de WhatsApp."""
import re


def normalizar_telefono_whatsapp(telefono):
    """Devuelve los dígitos internacionales o una cadena vacía si no es claro.

    Para países distintos de Uruguay y Argentina se exige + o 00, evitando
    adivinar el país de un número local. No verifica que exista en WhatsApp.
    """
    texto = str(telefono or "").strip()
    if not re.fullmatch(r"\+?[0-9\s().-]+", texto):
        return ""

    numero = re.sub(r"[^0-9]", "", texto)
    internacional = texto.startswith("+") or numero.startswith("00")
    if not texto.startswith("+") and numero.startswith("00"):
        numero = numero[2:]

    if not numero or numero.startswith("0") and internacional:
        return ""

    # Conservar los formatos internacionales de Uruguay y Argentina ya usados.
    if numero.startswith("598") and (internacional or len(numero) == 11):
        return numero if len(numero) == 11 else ""
    if numero.startswith("54") and (internacional or len(numero) in (12, 13)):
        if numero.startswith("549") and len(numero) == 13:
            return numero
        if not numero.startswith("549") and len(numero) == 12:
            return "549" + numero[2:]
        return ""

    # Un prefijo explícito tiene prioridad sobre cualquier formato local.
    if internacional:
        return numero if 7 <= len(numero) <= 15 else ""

    # Compatibilidad con celulares argentinos de Buenos Aires sin prefijo.
    if len(numero) == 10 and numero.startswith("11"):
        return "549" + numero

    # Formatos locales habituales de Uruguay, con o sin cero inicial.
    if len(numero) == 9 and numero.startswith("0"):
        numero = numero[1:]
    if len(numero) == 8 and not numero.startswith("0"):
        return "598" + numero

    return ""
