"""Без ключа и без базы: признак составного вопроса и налоги, названные по имени.

  python -m unittest tests.test_split_and_tax
"""
import re
import unittest

from app import rag_api as a
from app.textnorm import norm


def frags(question):
    return {frag for pat, frag in a.CODE_HINTS if re.search(pat, norm(question))}


def taxes(question):
    return [m[1] or m[2] for m in a._TAX_NAME.finditer(norm(question))]


class Split(unittest.TestCase):
    def setUp(self):
        self.old = a.llm.PROVIDER, a._store
        a.llm.PROVIDER = "openai"

        def asked_llm():
            raise LookupError      # дошли до кэша: вопрос признан составным
        a._store = asked_llm

    def tearDown(self):
        a.llm.PROVIDER, a._store = self.old

    def split(self, question):
        return a._split(a.expand(question), "uz", question)

    def test_synonyms_do_not_make_question_compound(self):
        for q in ("Bazaviy hisoblash miqdori (BHM) qancha?", "Viloyat hokimi qanday tayinlanadi?", "QQS stavkasi qancha?"):
            self.assertNotEqual(a.expand(q), q)
            self.assertEqual(self.split(q)[0], [], q)

    def test_compound_is_still_split(self):
        for q in ("Yer va mol-mulk solig'ini kim to'laydi?", "Eski Soliq kodeksidagi daromad soligʻi stavkalari amaldami? Hozir qancha?"):
            with self.assertRaises(LookupError):
                self.split(q)


class Tax(unittest.TestCase):
    def test_named_tax_leads_to_tax_code(self):
        for q in ("mol-mulk solig'ini to'lash majburiyati", "aksiz soligʻi stavkasi", "кто платит налог на имущество",
                  "ставка земельного налога", "QQS stavkasi"):
            self.assertIn("soliq kodeksi", frags(q), q)

    def test_land_tax_is_not_land_code(self):
        for q in ("yer solig'ini to'lash majburiyati", "Yer va mol-mulk solig'ini kim to'laydi?"):
            self.assertEqual(frags(q), {"soliq kodeksi"}, q)
        self.assertEqual(frags("Hokim yer ajratishi mumkinmi?"), {"yer kodeksi"})

    def test_tax_section(self):
        self.assertEqual(taxes("mol-mulk soligʻini kim toʻlaydi"), ["mol-mulk solig"])
        self.assertEqual(taxes("налог на имущество"), ["налог на имущ"])
        self.assertEqual(taxes("mehnat taʼtili"), [])


if __name__ == "__main__":
    unittest.main()
