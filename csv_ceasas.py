"""
csv_ceasas.py — lê as cotações diárias das 5 CEASAs oficiais (precos_banana_prata_AAAA-MM-DD.csv) no formato da tabela
mercado_precos do ERP: uma linha por praça e DIA DE COTAÇÃO, fonte 'ceasa', produto 'prata', unidade 'R$/kg'.

Só leitura de arquivo (nada de rede): quem envia é o supabase_upsert.py. Separado dele para o teste rodar sem segredo.
17/12/2026 (tarefa fe7c09c0 do ERP, mig 477): o cartão "Preço de mercado" do painel de confiabilidade vigia esta fonte
desde que a coleta do CEPEA parou (30/10/2026).
"""
import csv
from pathlib import Path

# Os arquivos de antes de 07/12/2026 tinham praças lidas em páginas de OUTRA CEASA (ex.: São Paulo pela página da
# CEASAMINAS); desde 07/12 cada praça vem da base da PRÓPRIA CEASA (collect_prices.yml). Só essas vão ao ERP.
CEASAS_DESDE = "2026-12-07"
PREFIXO_CEASAS = "precos_banana_prata_"


def ler_ceasas(pasta="."):
    """Todos os CSVs diários desde CEASAS_DESDE. A mesma cotação aparece em vários arquivos (a CEASA não cota todo dia e a
    coleta repete a última); quando a CEASA corrige o número de um dia, vale o do arquivo MAIS NOVO (ex.: CEAGESP de
    07/12/2026, 5,59 na 1ª leitura e 5,74 depois). Sem linha repetida no mesmo envio: o banco recusa o mesmo (data, fonte,
    produto, praça, unidade) duas vezes num pedido só."""
    por_chave = {}
    for arq in sorted(Path(pasta).glob(f"{PREFIXO_CEASAS}*.csv")):
        dia = arq.stem[len(PREFIXO_CEASAS):]
        if dia < CEASAS_DESDE:
            continue
        with open(arq, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                por_chave[(r["data_cotacao"], r["ceasa"])] = {
                    "data": r["data_cotacao"], "fonte": "ceasa",
                    "produto": "prata", "praca": r["ceasa"],
                    "unidade": "R$/kg", "valor": float(r["preco_kg"]),
                }
    return [por_chave[k] for k in sorted(por_chave)]
