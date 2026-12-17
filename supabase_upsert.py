"""
supabase_upsert.py — envia os CSVs de mercado para a tabela mercado_precos do ERP.

Upsert do arquivo INTEIRO a cada execução (idempotente pela UNIQUE
data+fonte+produto+praca+unidade): a primeira rodada faz o backfill do
histórico e as seguintes só acrescentam o que faltar — mesmo desenho do
clima-migrate. Fonte mestre continua sendo o CSV no repo.

Uso:
    python supabase_upsert.py          # CEPEA + IMA (rodada do IMA: sábado, segunda e quinta) — como sempre foi
    python supabase_upsert.py ceasa    # só as CEASAs (rodada diária da collect_prices)

17/12/2026 (tarefa fe7c09c0 do ERP, mig 477): as cotações das 5 CEASAs oficiais (precos_banana_prata_AAAA-MM-DD.csv)
passam a ir ao ERP como fonte 'ceasa' — o cartão "Preço de mercado" do painel de confiabilidade vigia essa fonte desde
que a coleta do CEPEA parou (30/10/2026). As CEASAs vão SÓ pela rodada delas (argumento ceasa): uma falha no envio delas
não derruba a rodada do IMA nem abre issue de "coleta do IMA falhou" (revisão de 17/12, N2). Requer a migração 477 no ar
(antes dela o banco recusa a fonte 'ceasa').

Requer env: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY.
"""
import csv
import json
import os
import sys
import urllib.request

from csv_ceasas import CEASAS_DESDE, ler_ceasas

LOTE = 500  # linhas por request


def upsert(linhas):
    base = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    url = f"{base}/rest/v1/mercado_precos?on_conflict=data,fonte,produto,praca,unidade"
    for i in range(0, len(linhas), LOTE):
        corpo = json.dumps(linhas[i:i + LOTE]).encode()
        req = urllib.request.Request(url, data=corpo, method="POST", headers={
            "apikey": key, "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        })
        with urllib.request.urlopen(req) as r:
            if r.status not in (200, 201, 204):
                sys.exit(f"ERRO upsert HTTP {r.status}")


def ler_cepea():
    linhas = []
    with open("cepea_banana_semanal.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            linhas.append({
                "data": r["data_cotacao"], "fonte": "cepea",
                "produto": r["produto"], "praca": r["regiao"],
                "unidade": r["unidade"], "valor": float(r["preco"]),
            })
    return linhas


def ler_ima():
    linhas = []
    with open("ima_ptv_banana_diario.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for produto, col in (("total", "total_t"), ("prata", "prata_t"),
                                 ("nanica", "nanica_t"), ("outras", "outras_t")):
                linhas.append({
                    "data": r["data"], "fonte": "ima_ptv",
                    "produto": produto, "praca": "Norte de Minas — PTV",
                    "unidade": "t", "valor": float(r[col]),
                })
    return linhas


if __name__ == "__main__":
    if sys.argv[1:] == ["ceasa"]:
        ceasas = ler_ceasas()
        upsert(ceasas)
        print(f"OK: {len(ceasas)} linhas upsertadas em mercado_precos (CEASAs desde {CEASAS_DESDE})")
    else:
        dados = ler_cepea() + ler_ima()
        upsert(dados)
        print(f"OK: {len(dados)} linhas upsertadas em mercado_precos (CEPEA + IMA)")
