from unittest import TestCase

from core.whatsapp_phone import normalizar_telefono_whatsapp


class WhatsAppPhoneTests(TestCase):
    def test_numeros_internacionales(self):
        casos = {
            "+57 321 555 0123": "573215550123",
            "0057 321 555 0123": "573215550123",
            "+55 (11) 95555-0123": "5511955550123",
            "+34 612 345 678": "34612345678",
            "+1 (202) 555-0123": "12025550123",
            "+53 5 555 0123": "5355550123",
            "+44 7700 900123": "447700900123",
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(normalizar_telefono_whatsapp(entrada), esperado)

    def test_uruguay_existente(self):
        for entrada in ("099 123 456", "99123456", "59899123456",
                        "+598 99 123 456", "00598 99 123 456"):
            with self.subTest(entrada=entrada):
                self.assertEqual(normalizar_telefono_whatsapp(entrada), "59899123456")

    def test_argentina_existente(self):
        for entrada in ("11 2345 6789", "5491123456789", "541123456789",
                        "+54 9 11 2345 6789", "+54 11 2345 6789",
                        "0054 9 11 2345 6789"):
            with self.subTest(entrada=entrada):
                self.assertEqual(normalizar_telefono_whatsapp(entrada), "5491123456789")

    def test_no_adivina_prefijos_ni_acepta_formatos_invalidos(self):
        for entrada in (None, "", "abc12345678", "+", "+0 123456789",
                        "000573215550123", "+57", "+1234567890123456",
                        "3215550123", "573215550123", "123456789",
                        "+598 99", "+54 11", "099123456 / 098123456"):
            with self.subTest(entrada=entrada):
                self.assertEqual(normalizar_telefono_whatsapp(entrada), "")
