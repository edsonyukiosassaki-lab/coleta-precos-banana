# -*- coding: utf-8 -*-
"""Testes da leitura das CEASAs que vai ao ERP (17/12/2026, tarefa fe7c09c0 do ERP, mig 477). Rodar:
    python -I tests/test_csv_ceasas.py
Lê os CSVs REAIS do repositório (nada fabricado) e não acessa a internet nem o banco.
"""
import re
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import csv_ceasas as u  # noqa: E402

# a lista PRIORIDADE de scripts/coletar_precos_ceasas.py: 5 por dia, Uberlândia e Juiz de Fora são reservas de BH
PRACAS = {"Belo Horizonte (CEASAMINAS)", "São Paulo (CEAGESP)", "Rio de Janeiro (CEASA RJ)", "Curitiba (CEASA PR)",
          "Vitória (CEASA ES)", "Uberlândia (CEASAMINAS)", "Juiz de Fora (CEASAMINAS)"}


class TestCeasasNoErp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.linhas = u.ler_ceasas(RAIZ)

    def test_ha_linhas_e_todas_no_formato_do_erp(self):
        self.assertGreater(len(self.linhas), 0)
        for x in self.linhas:
            self.assertEqual(set(x), {"data", "fonte", "produto", "praca", "unidade", "valor"})
            self.assertEqual((x["fonte"], x["produto"], x["unidade"]), ("ceasa", "prata", "R$/kg"))
            self.assertIn(x["praca"], PRACAS)
            self.assertRegex(x["data"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertIsInstance(x["valor"], float)
            self.assertGreater(x["valor"], 0)
            self.assertLess(x["valor"], 1000)

    def test_sem_chave_repetida_no_mesmo_envio(self):
        # o banco recusa o mesmo (data, fonte, produto, praça, unidade) duas vezes num pedido só
        chaves = [(x["data"], x["fonte"], x["produto"], x["praca"], x["unidade"]) for x in self.linhas]
        self.assertEqual(len(chaves), len(set(chaves)))

    def test_cotacao_corrigida_vale_a_leitura_mais_nova(self):
        # caso real: CEAGESP de 07/12/2026 lida 5,59 nos arquivos de 07 e 08/12 e 5,74 (corrigida) no de 09/12
        x = [l for l in self.linhas if l["data"] == "2026-12-07" and l["praca"] == "São Paulo (CEAGESP)"]
        self.assertEqual(len(x), 1)
        self.assertEqual(x[0]["valor"], 5.74)

    def test_arquivos_antes_de_07_12_ficam_de_fora(self):
        # o arquivo de 03/12 tinha São Paulo de 26/11 e Vitória de 27/11 lidos na página da CEASAMINAS (outra base): não vão
        self.assertTrue((RAIZ / "precos_banana_prata_2026-12-03.csv").exists())
        self.assertFalse([l for l in self.linhas if l["data"] < "2026-11-30"])
        self.assertFalse([l for l in self.linhas if l["data"] == "2026-11-26" and l["praca"] == "São Paulo (CEAGESP)"])

    def test_o_corte_e_pelo_dia_do_arquivo(self):
        self.assertEqual(u.CEASAS_DESDE, "2026-12-07")
        self.assertTrue(re.fullmatch(r"\d{4}-\d{2}-\d{2}", u.CEASAS_DESDE))


if __name__ == "__main__":
    unittest.main(verbosity=2)
