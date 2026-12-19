from datetime import date, time, timedelta
from django.test import SimpleTestCase
from .scheduling import en_descanso


class BreakTests(SimpleTestCase):
    def test_week(self):
        for offset in range(7):
            day = date(2026, 12, 14) + timedelta(days=offset)
            for minute in (0, 15, 30, 45):
                self.assertEqual(en_descanso(day, time(14, minute)), offset < 5)
            self.assertFalse(en_descanso(day, time(13, 30), 30))
            self.assertEqual(en_descanso(day, time(13, 45), 30), offset < 5)
            self.assertFalse(en_descanso(day, time(15), 60))
