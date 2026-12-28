"""Tests of the checks by program: finding a value in an answer, however it is written."""
import unittest

from localbench import checks


def found(kind, value, answer):
    return not checks.missing(answer, [{"kind": kind, "value": value}])


class Numbers(unittest.TestCase):
    def test_the_ways_of_writing_an_amount(self):
        for text in ("Total : 2 415,29 €", "total 2415,29", "2,415.29 euros", "**2\u202f415,29**", "2415.29", "2.415,29 €"):
            self.assertTrue(found("amount", 2415.29, text), text)
        for text in ("2 415,92", "2 184,77 €", "415,29", "12 415,29"):
            self.assertFalse(found("amount", 2415.29, text), text)

    def test_a_whole_number(self):
        self.assertTrue(found("amount", 212, "Le total HT devrait être de 212,00 €, pas 222,00 €."))
        self.assertTrue(found("amount", 45, "un déplacement de 45 € sera facturé"))
        self.assertFalse(found("amount", 212, "Total HT : 222,00 €. Les calculs sont justes."))
        self.assertFalse(found("number", 50, "novembre, avec 150 demandes"))

    def test_one_mark_and_three_digits_reads_both_ways(self):
        self.assertEqual(checks.numbers("1,240"), {1.24, 1240.0})
        self.assertEqual(checks.numbers("0,240"), {0.24})
        self.assertEqual(checks.numbers("1 240,00 et 980,50."), {1240.0, 1.0, 240.0, 980.5})

    def test_a_sentence_end_is_not_a_decimal(self):
        self.assertTrue(found("amount", 573.36, "Le total est 573,36."))


class Dates(unittest.TestCase):
    def test_the_ways_of_writing_a_date(self):
        for text in ("14 novembre 2026", "le 14 Novembre 2026.", "**Date :** 14/11/2026", "14.11.2026", "2026-11-14",
                     "November 14, 2026", "14 November 2026", "11/14/2026", "14 nov. 2026", "14/11/26"):
            self.assertTrue(found("date", "2026-11-14", text), text)
        for text in ("14 décembre 2026", "14 novembre", "14 novembre 2025", "4 novembre 2026", "14/12/2026"):
            self.assertFalse(found("date", "2026-11-14", text), text)

    def test_a_day_whatever_the_year(self):
        for text in ("mardi 19 janvier 2027 entre 13 h 30 et 16 h", "le 19 janvier", "le 1er rendez-vous est le 19/01", "January 19th"):
            self.assertTrue(found("day", "01-19", text), text)
        self.assertTrue(found("day", "01-08", "prévenez-nous avant le 8 janvier au 03 00 00 00 12"))
        self.assertFalse(found("day", "01-08", "avant le 18 janvier"))
        self.assertFalse(found("day", "01-19", "une lampe à 19,01 €"))

    def test_a_month(self):
        self.assertTrue(found("month", 8, "Le moins : août, avec 12 demandes."))
        self.assertTrue(found("month", 11, "nov. (50)"))
        self.assertFalse(found("month", 8, "septembre et octobre"))
        self.assertFalse(found("month", 3, "mardi prochain"))

    def test_a_time(self):
        for text in ("jeudi à 9 h 15", "9h15", "à 09:15"):
            self.assertTrue(found("time", "09:15", text), text)
        self.assertFalse(found("time", "09:15", "à 9 h 45"))


class Text(unittest.TestCase):
    def test_case_accents_and_emphasis_do_not_count(self):
        self.assertTrue(found("text", "Mesure B", "- **Mesure B** (1,42 > 1,20)"))
        self.assertTrue(found("text", "F-2026-0418", "facture `f-2026-0418`"))
        self.assertTrue(found("text", "3 cartouches", "commander 3  cartouches d'encre"))
        self.assertFalse(found("text", "Mesure D", "Les mesures B et C"))

    def test_what_is_missing_is_named(self):
        expected = [{"kind": "text", "value": "F-2026-0418", "shown": "F-2026-0418"},
                    {"kind": "amount", "value": 573.36, "shown": "573,36 €"}]
        self.assertEqual(checks.missing("Facture F-2026-0418, total TTC : 573,58 €", expected), expected[1:])

    def test_every_kind_has_a_checker(self):
        self.assertEqual(set(checks.CHECKERS), {"text", "amount", "number", "date", "day", "month", "time"})


if __name__ == "__main__":
    unittest.main()
