#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Coleta diária de cotações de Banana Prata por CEASA — CADA PRAÇA PELA BASE DA PRÓPRIA CEASA (07/12/2026).

História: 09/11/2026 o Agrolink saiu (site refeito e termos de uso proíbem robôs). Até 07/12/2026 BH, São Paulo e
Vitória vinham da página-resumo "Preço mais comum nos Estados" da CEASAMINAS — que parou em 30/11 (BH ficou em 4,75
com o boletim diário de BH em 5,00) e trazia SP e ES de segunda mão, com dias de atraso. Pedido do Edson (07/12):
cada CEASA pela base dela, com histórico, citando a fonte. Nada de página-resumo nem site de divulgação.

Fontes (todas de órgão público, sem login; identificação honesta, poucos acessos):
- Belo Horizonte: CEASAMINAS, boletim diário completo do mercado Grande BH (GET por data, histórico desde
  11/2021). BANANA PRATA CLIM EXT, preço COMUM, em KG. Publica seg/qua/sex.
- São Paulo: CEAGESP, cotação de FRUTAS do dia (formulário público, POST por data, guarda histórico). Linha
  BANANA PRATA MG, classe PRIMEIRA (a mais alta lá; equivale à EXTRA das outras CEASAs), preço COMUM, em KG.
  Origem MG por decisão do Edson (07/12/2026): é a banana do Norte de Minas vendida em São Paulo. Publica seg/qua/sex.
- Rio de Janeiro: CEASA-RJ, boletim diário (PDF): BANANA PRATA Extra, caixa de 20 kg, preço MODAL ÷ 20. O site recusa
  o GitHub; quem lê é o PC do Edson (--so-rio, pc/coleta-pc.ps1) — e desde 07/12 ele REPESCA os dias publicados
  que faltam na série (PC desligado não perde mais boletim). Aqui entra a cotação mais nova de rio/precos_rio_ceasarj.csv.
- Curitiba: CEASA-PR, coleta diária (PDF): BANANA PRATA, caixa de 20 kg, MAIS COMUM do dia ÷ 20.
- Vitória: CEASA-ES, boletim diário completo do mercado Grande Vitória, no servidor da própria CEASA-ES (mesmo
  sistema da CEASAMINAS). BANANA PRATA CLIM EXT, preço COMUM, em KG. Publica todo dia útil.
- Reservas (só são lidas se faltar praça): Uberlândia e Juiz de Fora, boletim diário de cada unidade da
  CEASAMINAS — cotam a prata extra em caixa (16 e 18 kg): preço da caixa ÷ peso da caixa.
Cada praça entra com a ÚLTIMA cotação publicada dentro de DIAS_FRESCO dias (a CEASA não publica todo dia).

Saída: precos_banana_prata_AAAA-MM-DD.csv (ceasa,preco_kg,data_cotacao,fonte), o MESMO formato e os MESMOS
nomes de praça que o boletim-semanal-banana já lê. A data é a de Brasília (o GitHub roda em UTC).

Guardrails (falham o job SEM gravar CSV — a issue automática do workflow avisa):
- menos de N_PRACAS praças com cotação fresca;
- preço fora da faixa de sanidade;
- página do mercado errado, unidade inesperada, data diferente da pedida;
- (preço, data) idênticos aos últimos CONGELAMENTO CSVs = nenhuma fonte andou = fonte parada.
  Preço igual com data andando é mercado estável, não alarme (Curitiba ficou em R$ 4,00 por semanas).

Uso:
  python scripts/coletar_precos_ceasas.py                          # coleta de hoje e grava o CSV
  python scripts/coletar_precos_ceasas.py --seco                   # coleta de hoje, só imprime
  python scripts/coletar_precos_ceasas.py --seco --data 2026-11-30 # ensaio: as 5 praças como se fosse aquele dia
  python scripts/coletar_precos_ceasas.py --de 2026-10-19 --ate 2026-11-09   # teste: Rio e Curitiba dia a dia
"""
import argparse
import csv
import io
import re
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from calendar import monthrange
from urllib.parse import quote, unquote, urljoin

RAIZ = Path(__file__).resolve().parent.parent
UA = 'coleta-precos-banana/2.0 (robo de boletim semanal de precos; poucos acessos por dia)'

DIAS_FRESCO = 7      # cotação mais velha que isso não entra (mesma régua do boletim)
N_PRACAS = 5         # o boletim exige exatamente 5 (guardrails.ts do boletim)
CONGELAMENTO = 5     # nº de CSVs anteriores idênticos em (preço, data) que caracteriza fonte parada
PRECO_MIN, PRECO_MAX = 1.0, 15.0
CAIXA_KG = 20        # Rio e Curitiba cotam a prata em caixa de 20 kg; outro peso = layout mudou → para
REPESCA_RIO_DIAS = 31  # o PC relê os boletins do Rio publicados nestes dias que ainda faltam na série
PAUSA = 1.0          # segundos entre um pedido e outro à mesma CEASA (as páginas são geradas na hora)

# Ordem de preferência: as N_PRACAS primeiras com cotação fresca entram. Nomes = os que o boletim usa
# (ele casa praça pelo nome na variação semanal) — NÃO mudar sem mudar o boletim junto.
PRIORIDADE = [
    'Belo Horizonte (CEASAMINAS)',
    'São Paulo (CEAGESP)',
    'Rio de Janeiro (CEASA RJ)',
    'Curitiba (CEASA PR)',
    'Vitória (CEASA ES)',
    'Uberlândia (CEASAMINAS)',     # reserva
    'Juiz de Fora (CEASAMINAS)',   # reserva
]

# Índice anual do boletim do CEASA-RJ (uma página por ano, com um link por mês). Desde 07/12/2026 o robô acha o
# índice de cada ano na página "Cotação" da CEASA-RJ (links "2026", "2025"…) — antes era só este endereço fixo e
# o Rio pararia em 01/01/2027. O fixo fica de reserva, se a página "Cotação" mudar.
URL_RJ_COTACAO = 'https://www.rj.gov.br/ceasa/Cota%C3%A7%C3%A3o'
RJ_INDICE_ANO = {2026: 'https://www.rj.gov.br/ceasa/node/600'}
URL_PR_ANO = 'https://www.ceasa.pr.gov.br/Pagina/Cotacao-Diaria-de-Precos-{ano}'
MESES = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho', 'Agosto', 'Setembro',
         'Outubro', 'Novembro', 'Dezembro']


class ErroFonte(Exception):
    """A fonte respondeu, mas não do jeito esperado (layout, unidade, data) — essa praça fica de fora."""


class ErroRede(ErroFonte):
    """A fonte não respondeu (3 tentativas) — não adianta pedir os dias anteriores agora."""


class ErroGuardrail(Exception):
    """Dados insuficientes ou suspeitos — o CSV do dia NÃO é gravado."""


def cotacao(ceasa: str, preco: float, dia: date, fonte: str) -> dict:
    return {'ceasa': ceasa, 'preco_kg': round(preco, 2), 'data_cotacao': dia, 'fonte': fonte}


def num_br(s: str) -> float:
    """'3,75' / '1.234,50' / '3.75' / '17' → float."""
    s = s.strip()
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    return float(s)


def data_br(s: str) -> date:
    return datetime.strptime(s, '%d/%m/%Y').date()


def hoje_brasilia() -> date:
    """O GitHub roda em UTC: a rodada depois das 21h de Brasília contava o dia seguinte (achado de 05/12/2026)."""
    return datetime.now(timezone(timedelta(hours=-3))).date()


# ── boletins diários da CEASAMINAS e da CEASA-ES (mesmo sistema; histórico por data, GET simples) ────────
# Achado em 09/11/2026 (BH) e 07/12/2026 (Vitória, Uberlândia, Juiz de Fora): o "Boletim Diário de Preços Completo"
# abre por GET, sem sessão nem formulário (data em MÊS/DIA/ANO). Dia sem boletim devolve a página com "Mercado:"
# vazio. A CEASA-ES escreve "Data Pesquisada:" no lugar de "Data:".
URL_CM_BOLETIM = 'https://minas1.ceasa.mg.gov.br/detec/boletim_completo/boletim_completo.php'
URL_ES_BOLETIM = 'http://200.198.51.71/detec/boletim_completo_es/boletim_completo_es.php'
MERCOD_GRANDE_BH = 214
# praça: (endereço, código do mercado, "Mercado:" escrito na página, fonte no CSV — SEM vírgula)
MERCADOS_BOLETIM = {
    'Belo Horizonte (CEASAMINAS)': (URL_CM_BOLETIM, MERCOD_GRANDE_BH, 'CEASA-MG UNIDADE GRANDE BH',
                                    'CEASAMINAS (boletim diário - Grande BH)'),
    'Vitória (CEASA ES)': (URL_ES_BOLETIM, 211, 'CEASA-ES UNID GRANDE VITORIA',
                           'CEASA-ES (boletim diário - Grande Vitória)'),
    'Uberlândia (CEASAMINAS)': (URL_CM_BOLETIM, 218, 'CEASA-MG UNIDADE UBERLANDIA',
                                'CEASAMINAS (boletim diário - Uberlândia)'),
    'Juiz de Fora (CEASAMINAS)': (URL_CM_BOLETIM, 217, 'CEASA-MG UNIDADE JUIZ DE FORA',
                                  'CEASAMINAS (boletim diário - Juiz de Fora)'),
}


def url_boletim(base: str, mercod: int, dia: date) -> str:
    parms = f'mercod?#?{mercod}?@?data?#?{dia.strftime("%m/%d/%Y")}?@?numero?#?1?@?'
    return f'{base}?nmgp_parms={quote(parms, safe="")}'


def url_boletim_ceasaminas(mercod: int, dia: date) -> str:
    return url_boletim(URL_CM_BOLETIM, mercod, dia)


def ler_boletim_diario(html: str, ceasa: str) -> dict:
    _, _, mercado, fonte = MERCADOS_BOLETIM[ceasa]
    d = re.search(r'Data(?:\s+Pesquisada)?:\s*(\d{2}/\d{2}/\d{4})', html)
    if not d:
        raise ErroFonte('boletim diário: sem data (página de erro)')
    merc = re.search(r'Mercado:\s*([^<]*?)\s*<', html)
    merc = merc.group(1).strip().upper() if merc else ''
    if not merc:
        raise ErroFonte('boletim diário: sem boletim neste dia')
    if merc != mercado:
        raise ErroFonte(f'boletim diário: página do mercado "{merc}", esperado "{mercado}"')
    m = re.search(r'id="id_sc_field_prdnom_(\d+)">\s*BANANA PRATA CLIM EXT\s*<', html)
    if not m:
        raise ErroFonte('boletim diário: linha BANANA PRATA CLIM EXT não encontrada')
    n = m.group(1)
    campo = lambda nome: re.search(rf'id="id_sc_field_{nome}_{n}">\s*([^<]*?)\s*<', html)
    un, comum = campo('embdesresu'), campo('pboprccomum')
    emb = un.group(1).strip().upper() if un else '?'
    cx = re.fullmatch(r'CX\s*(\d+)\s*KG', emb)
    kg = 1 if emb == 'KG' else int(cx.group(1)) if cx else None
    if not kg:
        raise ErroFonte(f'boletim diário: prata extra em embalagem inesperada ({emb})')
    if not comum or not comum.group(1):
        raise ErroFonte('boletim diário: prata extra sem preço comum')
    return cotacao(ceasa, num_br(comum.group(1)) / kg, data_br(d.group(1)), fonte)


def ler_ceasaminas_boletim(html: str) -> dict:
    return ler_boletim_diario(html, 'Belo Horizonte (CEASAMINAS)')


# ── CEAGESP (São Paulo) ─────────────────────────────────────────────────────────────────────────────────
# 07/12/2026: a cotação do dia sai de um formulário público (POST cot_grupo + cot_data) e a CEAGESP guarda os dias
# anteriores. Dia sem cotação de frutas devolve a página sem a tabela. "O dado é público, só citar" (Edson, 07/12).
URL_CEAGESP = 'https://ceagesp.gov.br/cotacoes/'
CEAGESP_PRODUTO, CEAGESP_CLASSE = 'BANANA PRATA MG', 'PRIMEIRA'
CEAGESP_FONTE = 'CEAGESP (prata MG primeira - comum)'
CEAGESP_COLUNAS = ['Produto', 'Classificação', 'Uni/Peso', 'Menor', 'Comum', 'Maior', 'Quilo']


def ler_ceagesp(html: str) -> dict:
    t = re.sub(r'<script.*?</script>|<style.*?</style>', '', html, flags=re.S | re.I)
    linhas = []
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', t, flags=re.S | re.I):
        cel = [re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', '', c))).strip()
               for c in re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', tr, flags=re.S | re.I)]
        if cel:
            linhas.append(cel)
    cab = next((c[0] for c in linhas if c and c[0].startswith('Categoria:')), None)
    if cab is None:
        raise ErroFonte('CEAGESP: sem tabela de cotação neste dia')
    d = re.search(r'Categoria:\s*FRUTAS\s+Data:\s*(\d{2}/\d{2}/\d{4})', cab)
    if not d:
        raise ErroFonte(f'CEAGESP: cabeçalho inesperado ({cab[:60]})')
    if CEAGESP_COLUNAS not in linhas:
        raise ErroFonte('CEAGESP: as colunas da tabela mudaram')
    alvo = [c for c in linhas if len(c) == len(CEAGESP_COLUNAS) and c[0] == CEAGESP_PRODUTO and c[1] == CEAGESP_CLASSE]
    if len(alvo) != 1:
        raise ErroFonte(f'CEAGESP: linha {CEAGESP_PRODUTO} {CEAGESP_CLASSE} não encontrada ({len(alvo)} achadas)')
    _, _, uni, _, comum, _, quilo = alvo[0]
    if uni.upper() != 'KG' or quilo != '1':
        raise ErroFonte(f'CEAGESP: prata MG fora de KG ({uni} / {quilo})')
    return cotacao('São Paulo (CEAGESP)', num_br(comum), data_br(d.group(1)), CEAGESP_FONTE)


# ── PDFs (Rio e Curitiba) ───────────────────────────────────────────────────────────────────────────────
def texto_pdf(conteudo: bytes) -> str:
    from pypdf import PdfReader  # import aqui: o resto do módulo (e os testes de HTML) não depende dele
    return '\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(conteudo)).pages)


DINHEIRO = r'\d{1,3}(?:\.\d{3})*,\d{2}'


def ler_rj(texto: str) -> dict:
    d = re.search(r'Dia Semana:\s*\S+\s+(\d{2}/\d{2}/\d{4})', texto)
    if not d:
        raise ErroFonte('CEASA-RJ: data do boletim não encontrada')
    m = re.search(rf'^BANANA PRATA\b[^\n]*?\bCx\s*(\d+)\s*kg\b\s+(?:-?[\d.]+,\d+%|S/C)\s+({DINHEIRO})\s+({DINHEIRO})\s+({DINHEIRO})',
                  texto, re.M)
    if not m:
        raise ErroFonte('CEASA-RJ: linha da BANANA PRATA com mín/modal/máx não encontrada (sem cotação no dia ou layout mudou)')
    if int(m.group(1)) != CAIXA_KG:
        raise ErroFonte(f'CEASA-RJ: prata cotada em caixa de {m.group(1)} kg (esperado {CAIXA_KG}) — conferir antes de dividir')
    modal = num_br(m.group(3))
    # fonte SEM vírgula: o boletim lê o CSV com split(',') simples (parsePrecosCsv)
    return cotacao('Rio de Janeiro (CEASA RJ)', modal / CAIXA_KG, data_br(d.group(1)), 'CEASA-RJ (boletim diário - modal)')


def ler_pr_curitiba(texto: str) -> dict:
    if 'CEASA - CURITIBA' not in texto:
        raise ErroFonte('CEASA-PR: o PDF não é do mercado de Curitiba')
    d = re.search(r'Data da Coleta:\s*(\d{2}/\d{2}/\d{4})', texto)
    if not d:
        raise ErroFonte('CEASA-PR: data da coleta não encontrada')
    no_bloco = False
    for linha in texto.splitlines():
        if linha.strip() == 'BANANA':
            no_bloco = True
            continue
        if no_bloco and not linha[:1].isspace():
            no_bloco = False   # o bloco de um produto são as linhas recuadas logo abaixo do nome dele
        if no_bloco:
            m = re.match(r'^\s+PRATA\s+cx\s*(\d+)\s*kg\b(.*)$', linha, re.I)
            if m:
                if int(m.group(1)) != CAIXA_KG:
                    raise ErroFonte(f'CEASA-PR: prata cotada em caixa de {m.group(1)} kg (esperado {CAIXA_KG})')
                precos = re.findall(DINHEIRO, m.group(2))   # mín, MAIS COMUM do dia, máx, mais comum do dia anterior
                if len(precos) < 2:
                    raise ErroFonte('CEASA-PR: linha da prata sem o preço mais comum')
                return cotacao('Curitiba (CEASA PR)', num_br(precos[1]) / CAIXA_KG, data_br(d.group(1)),
                               'CEASA-PR (Curitiba - mais comum)')
    raise ErroFonte('CEASA-PR: BANANA PRATA não encontrada no bloco BANANA')


def links_rj(html: str) -> dict:
    links = {}
    for href in re.findall(r'href="([^"]+\.pdf)"', html):
        m = re.search(r'(\d{2}) (\d{2}) (\d{4})(?:_\d+)?\.pdf$', unquote(href))
        if m:
            dia = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            links.setdefault(dia, urljoin('https://www.rj.gov.br/', href))
    return links


def links_pr(html: str) -> dict:
    links = {}
    for href, dd, mm, aaaa in re.findall(
            r'href="([^"]*/documento/\d{4}-\d{2}/cotacaopdf(\d{2})(\d{2})(\d{4})(?:_\d+)?\.pdf)"', html):
        links.setdefault(date(int(aaaa), int(mm), int(dd)), urljoin('https://www.ceasa.pr.gov.br/', href))
    return links


def links_rj_anos(html_cotacao: str) -> dict:
    """{ano: url do índice anual} a partir da página "Cotação" do CEASA-RJ (links cujo texto é só o ano)."""
    return {int(ano): urljoin('https://www.rj.gov.br/', href)
            for href, ano in re.findall(r'<a[^>]*href="([^"]*node/\d+)"[^>]*>(?:\s|<(?!/?a\b)[^>]+>)*(20\d\d)'
                                        r'(?:\s|<(?!/?a\b)[^>]+>)*</a>', html_cotacao)}


def links_rj_meses(html_indice: str) -> dict:
    """{número do mês: url da página do mês} a partir do índice anual do CEASA-RJ."""
    saida = {}
    for href, nome in re.findall(r'href="([^"]*node/\d+)"[^>]*>\s*<strong>\s*([A-Za-zç]+)', html_indice):
        if nome in MESES:
            saida[MESES.index(nome) + 1] = urljoin('https://www.rj.gov.br/', href)
    return saida


# ── escolha das 5 praças e travas ───────────────────────────────────────────────────────────────────────
def escolher(cots: list, hoje: date, log=print) -> list:
    mais_nova = {}
    for x in cots:                      # mesma praça por duas fontes: vale a cotação mais nova (empate: a 1ª lida)
        atual = mais_nova.get(x['ceasa'])
        if atual is None or x['data_cotacao'] > atual['data_cotacao']:
            mais_nova[x['ceasa']] = x
    escolhidas = []
    for nome in PRIORIDADE:
        x = mais_nova.get(nome)
        if x is None:
            continue
        idade = (hoje - x['data_cotacao']).days
        if idade < 0 or idade > DIAS_FRESCO:
            log(f'  descartada {nome}: cotação de {x["data_cotacao"].isoformat()} fora da janela de {DIAS_FRESCO} dias')
            continue
        if not (PRECO_MIN <= x['preco_kg'] <= PRECO_MAX):
            log(f'  descartada {nome}: preço fora da faixa (R$ {x["preco_kg"]})')
            continue
        escolhidas.append(x)
        if len(escolhidas) == N_PRACAS:
            break
    return escolhidas


def _assinatura(vetor) -> set:
    return {(x['ceasa'], round(float(x['preco_kg']), 2), str(x['data_cotacao'])) for x in vetor}


def checar_congelamento(escolhidas: list, anteriores: list) -> None:
    if len(anteriores) < CONGELAMENTO:
        return
    hoje = _assinatura(escolhidas)
    if all(_assinatura(a) == hoje for a in anteriores[-CONGELAMENTO:]):
        raise ErroGuardrail(f'preços E datas idênticos aos últimos {CONGELAMENTO} CSVs — nenhuma fonte andou '
                            '(fonte parada?). Verificar as páginas manualmente antes de liberar.')


def linhas_csv(escolhidas: list) -> list:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\n')
    w.writerow(['ceasa', 'preco_kg', 'data_cotacao', 'fonte'])
    for x in escolhidas:
        w.writerow([x['ceasa'], x['preco_kg'], x['data_cotacao'].isoformat(), x['fonte']])
    return buf.getvalue().splitlines()


# ── rede ────────────────────────────────────────────────────────────────────────────────────────────────
class Rede:
    """GET/POST com identificação honesta, 3 tentativas com espera crescente e cache por execução."""

    def __init__(self):
        import requests
        self.sessao = requests.Session()
        self.sessao.headers['User-Agent'] = UA
        self.cache = {}

    def _pedir(self, chave, fazer) -> bytes:
        if chave in self.cache:
            return self.cache[chave]
        erro = None
        for tentativa in range(3):
            try:
                r = fazer()
                r.raise_for_status()
                self.cache[chave] = r.content
                return r.content
            except Exception as e:  # rede instável: tenta de novo (5 s, 15 s)
                erro = e
                if tentativa < 2:
                    time.sleep(5 + 10 * tentativa)
        raise ErroRede(f'sem resposta de {chave[0]}: {erro}')

    def get(self, url: str) -> bytes:
        return self._pedir((url,), lambda: self.sessao.get(url, timeout=60))

    def post(self, url: str, dados: dict) -> bytes:
        return self._pedir((url, tuple(sorted(dados.items()))), lambda: self.sessao.post(url, data=dados, timeout=60))


def ultima_cotacao(obter, hoje: date, nome: str, pausa: float = PAUSA) -> dict:
    """A cotação mais nova publicada de hoje para trás, dentro de DIAS_FRESCO dias (só dias úteis): BH e CEAGESP
    publicam seg/qua/sex, feriado não tem boletim. Fonte fora do ar (ErroRede) para na hora — não insiste dia a dia."""
    motivos = []
    for k in range(DIAS_FRESCO + 1):
        dia = hoje - timedelta(days=k)
        if dia.weekday() >= 5:
            continue
        try:
            x = obter(dia)
            if x['data_cotacao'] != dia:
                raise ErroFonte(f'pedido {dia.strftime("%d/%m")}, veio {x["data_cotacao"].strftime("%d/%m")}')
            return x
        except ErroRede:
            raise
        except (ErroFonte, ValueError) as e:   # ValueError: preço ou data com texto ("-", "&nbsp;") — só este dia
            motivos.append(f'{dia.strftime("%d/%m")}: {e}')
            time.sleep(pausa)
    raise ErroFonte(f'{nome}: nenhuma cotação de {(hoje - timedelta(days=DIAS_FRESCO)).strftime("%d/%m")} a '
                    f'{hoje.strftime("%d/%m")} ({"; ".join(motivos[-3:])})')


def ultima_do_boletim(rede: Rede, ceasa: str, hoje: date) -> dict:
    base, mercod, _, _ = MERCADOS_BOLETIM[ceasa]
    return ultima_cotacao(
        lambda dia: ler_boletim_diario(rede.get(url_boletim(base, mercod, dia)).decode('utf-8', 'replace'), ceasa),
        hoje, ceasa)


def ultima_ceagesp(rede: Rede, hoje: date) -> dict:
    return ultima_cotacao(
        lambda dia: ler_ceagesp(rede.post(URL_CEAGESP, {'cot_grupo': 'FRUTAS', 'cot_data': dia.strftime('%d/%m/%Y')})
                                .decode('utf-8', 'replace')),
        hoje, 'São Paulo (CEAGESP)')


def _pdf_do_dia(rede: Rede, links: dict, alvo: date, ler) -> dict:
    """PDF mais recente com data <= alvo dentro da janela de frescor; confere que a data do PDF bate com a do link."""
    candidatos = sorted(d for d in links if d <= alvo and (alvo - d).days <= DIAS_FRESCO)
    if not candidatos:
        raise ErroFonte(f'nenhum PDF entre {(alvo - timedelta(days=DIAS_FRESCO)).isoformat()} e {alvo.isoformat()}')
    dia = candidatos[-1]
    x = ler(texto_pdf(rede.get(links[dia])))
    if x['data_cotacao'] != dia:
        raise ErroFonte(f'o PDF de {dia.isoformat()} traz data {x["data_cotacao"].isoformat()} por dentro')
    return x


def links_rj_periodo(rede: Rede, de: date, ate: date, log=print) -> dict:
    """{dia: url do PDF} dos boletins do CEASA-RJ publicados entre `de` e `ate` (pode atravessar meses e anos).
    Ano cujo índice a CEASA-RJ ainda não publicou (começo de janeiro) fica de fora com aviso; nenhum boletim no
    período inteiro é erro."""
    try:   # a página "Cotação" fora do ar ou mudada não pode derrubar o Rio enquanto o endereço fixo responde
        anos = links_rj_anos(rede.get(URL_RJ_COTACAO).decode('utf-8', 'replace'))
    except ErroFonte as e:
        log(f'  CEASA-RJ: a página "Cotação" não abriu ({e}) — usando o endereço fixo')
        anos = {}
    if not anos:
        log('  CEASA-RJ: sem a lista de anos da página "Cotação" — usando o endereço fixo')
    indices = {**RJ_INDICE_ANO, **anos}
    links, mes = {}, date(de.year, de.month, 1)
    while mes <= ate:
        if mes.year not in indices:
            log(f'  CEASA-RJ: índice do ano {mes.year} ainda não está na página "Cotação" — {mes.month:02d}/{mes.year} fica de fora')
        else:
            meses = links_rj_meses(rede.get(indices[mes.year]).decode('utf-8', 'replace'))
            if mes.month in meses:
                links.update(links_rj(rede.get(meses[mes.month]).decode('utf-8', 'replace')))
        mes = date(mes.year + mes.month // 12, mes.month % 12 + 1, 1)
    links = {d: u for d, u in links.items() if de <= d <= ate}
    if not links:
        raise ErroFonte(f'CEASA-RJ: nenhum boletim publicado de {de.isoformat()} a {ate.isoformat()}')
    return links


def coletar_rj(rede: Rede, alvo: date) -> dict:
    return _pdf_do_dia(rede, links_rj_periodo(rede, alvo - timedelta(days=DIAS_FRESCO), alvo), alvo, ler_rj)


def coletar_pr(rede: Rede, alvo: date) -> dict:
    links = {}
    for ano in {alvo.year, (alvo - timedelta(days=DIAS_FRESCO)).year}:
        links.update(links_pr(rede.get(URL_PR_ANO.format(ano=ano)).decode('utf-8', 'replace')))
    return _pdf_do_dia(rede, links, alvo, ler_pr_curitiba)


# ── Rio pelo PC do Edson ────────────────────────────────────────────────────────────────────────────────
# 09/11/2026: o site do CEASA-RJ recusa a conexão vinda do GitHub (fora do Brasil) e funciona do PC dele. Uma tarefa
# do Agendador do Windows (pc/coleta-pc.ps1) roda `--so-rio` e manda esta série ao GitHub; o robô do GitHub usa a
# cotação mais nova dela. 07/12/2026: o PC perdia o boletim dos dias em que estava desligado (18, 25 e 26/11) —
# agora relê todo dia publicado nos últimos REPESCA_RIO_DIAS dias que falta na série.
ARQ_RIO_PC = RAIZ / 'rio' / 'precos_rio_ceasarj.csv'


def ler_serie_rio(texto: str) -> list:
    linhas = [l for l in texto.strip().splitlines()[1:] if l.strip()] if texto.strip() else []
    return [cotacao(r[0].strip(), float(r[1]), date.fromisoformat(r[2].strip()), ','.join(r[3:]).strip())
            for r in csv.reader(linhas)]


def atualizar_serie_rio(serie: list, nova: dict) -> list:
    """Um registro por dia de cotação; o mesmo dia lido de novo vale a leitura mais recente (PDF corrigido)."""
    por_dia = {x['data_cotacao']: x for x in serie}
    por_dia[nova['data_cotacao']] = nova
    return [por_dia[d] for d in sorted(por_dia)]


def rio_do_pc(texto: str, ate: date = None):
    serie = [x for x in ler_serie_rio(texto) if ate is None or x['data_cotacao'] <= ate]
    return max(serie, key=lambda x: x['data_cotacao']) if serie else None


def dias_para_ler_rio(serie: list, publicados, hoje: date) -> list:
    """Dias publicados (até hoje) que faltam na série, mais o publicado mais novo — que é sempre relido (PDF corrigido)."""
    tem = {x['data_cotacao'] for x in serie}
    ate_hoje = sorted(d for d in publicados if d <= hoje)
    faltam = [d for d in ate_hoje if d not in tem]
    if ate_hoje and ate_hoje[-1] not in faltam:
        faltam.append(ate_hoje[-1])
    return faltam


def recompor_mes(rede: Rede, mes: str, log=print) -> list:
    """Mês inteiro só com fontes OFICIAIS que guardam histórico (09/11/2026, para o vídeo da porteira de outubro):
    BH pelo boletim diário da CEASAMINAS (dia útil a dia útil), Rio e Curitiba pelos PDFs de cada dia, uma vez cada.
    São Paulo e Vitória ficaram de fora em 09/11 (a página-resumo da CEASAMINAS só mostrava o preço do dia); desde
    07/12 as duas têm base própria com histórico — para ensaio delas, usar --seco --data."""
    ano, m = map(int, mes.split('-'))
    cots = []
    for dia in (date(ano, m, d) for d in range(1, monthrange(ano, m)[1] + 1)):
        if dia.weekday() >= 5:
            continue
        try:
            x = ler_ceasaminas_boletim(rede.get(url_boletim_ceasaminas(MERCOD_GRANDE_BH, dia)).decode('utf-8', 'replace'))
            if x['data_cotacao'] != dia:
                raise ErroFonte(f'pedido {dia.isoformat()}, veio {x["data_cotacao"].isoformat()}')
            cots.append(x)
            log(f'  BH {dia.isoformat()}: R$ {x["preco_kg"]:.2f}')
        except (ErroFonte, ValueError) as e:
            log(f'  BH {dia.isoformat()}: sem cotação ({e})')
        time.sleep(PAUSA)   # boletim é gerado na hora pelo banco deles — sem pressa

    def links_rj_mes() -> dict:   # log repassado: no --recompor a saída padrão é o próprio CSV
        return links_rj_periodo(rede, date(ano, m, 1), date(ano, m, monthrange(ano, m)[1]), log=log)

    def links_pr_mes() -> dict:
        return links_pr(rede.get(URL_PR_ANO.format(ano=ano)).decode('utf-8', 'replace'))

    for nome, obter, ler in [('Rio', links_rj_mes, ler_rj), ('Curitiba', links_pr_mes, ler_pr_curitiba)]:
        try:
            links = {d: u for d, u in obter().items() if (d.year, d.month) == (ano, m)}
        except ErroFonte as e:
            log(f'  {nome}: FONTE FALHOU ({e})')
            continue
        for dia in sorted(links):
            try:
                x = ler(texto_pdf(rede.get(links[dia])))
                if x['data_cotacao'] != dia:
                    raise ErroFonte(f'PDF de {dia.isoformat()} traz {x["data_cotacao"].isoformat()} por dentro')
                cots.append(x)
                log(f'  {nome} {dia.isoformat()}: R$ {x["preco_kg"]:.2f}')
            except (ErroFonte, ValueError) as e:
                log(f'  {nome} {dia.isoformat()}: fora ({e})')
    return sorted(cots, key=lambda x: (x['data_cotacao'], PRIORIDADE.index(x['ceasa'])))


def coletar_tudo(rede: Rede, hoje: date) -> list:
    cots = []

    def rio_pelo_pc() -> list:
        if not ARQ_RIO_PC.exists():
            raise ErroFonte(f'{ARQ_RIO_PC.relative_to(RAIZ)} ainda não existe (tarefa do PC nunca rodou)')
        x = rio_do_pc(ARQ_RIO_PC.read_text(encoding='utf-8'), ate=hoje)
        if x is None:
            raise ErroFonte('série do Rio pelo PC vazia')
        return [x]

    def rodar(fontes):
        for nome, fazer in fontes:
            try:
                lidas = fazer()
                cots.extend(lidas)
                for x in lidas:
                    print(f'  {nome}: {x["ceasa"]} R$ {x["preco_kg"]:.2f} ({x["data_cotacao"].isoformat()})')
            except (ErroFonte, ValueError) as e:   # uma praça com número estragado não derruba a coleta do dia
                print(f'  FONTE FALHOU — {nome}: {e}')

    # ordem importa no empate de data: o Rio do PDF lido aqui (só funciona fora do GitHub), depois o que o PC mandou
    rodar([('CEASA-RJ', lambda: [coletar_rj(rede, hoje)]),
           ('CEASA-RJ pelo PC', rio_pelo_pc),
           ('CEASA-PR', lambda: [coletar_pr(rede, hoje)]),
           ('CEASAMINAS boletim diário', lambda: [ultima_do_boletim(rede, 'Belo Horizonte (CEASAMINAS)', hoje)]),
           ('CEAGESP', lambda: [ultima_ceagesp(rede, hoje)]),
           ('CEASA-ES boletim diário', lambda: [ultima_do_boletim(rede, 'Vitória (CEASA ES)', hoje)])])
    if len(escolher(cots, hoje, log=lambda s: None)) < N_PRACAS:
        print('  faltou praça — lendo as reservas')
        rodar([(f'CEASAMINAS boletim diário ({p.split(" (")[0]})', lambda p=p: [ultima_do_boletim(rede, p, hoje)])
               for p in ('Uberlândia (CEASAMINAS)', 'Juiz de Fora (CEASAMINAS)')])
    return cots


def ler_csv(caminho: Path) -> list:
    with open(caminho, encoding='utf-8') as f:
        return list(csv.DictReader(f))


def so_rio(rede: Rede, arq: Path, hoje: date, execucao: str) -> None:
    """Tarefa do PC: atualiza a série do Rio com o boletim mais novo E os dias publicados que ainda faltam."""
    serie = ler_serie_rio(arq.read_text(encoding='utf-8')) if arq.exists() else []
    try:
        publicados = links_rj_periodo(rede, hoje - timedelta(days=REPESCA_RIO_DIAS), hoje)
    except ErroFonte as e:
        print(f'[{execucao}] fim: FALHOU')
        sys.exit(f'RIO: {e}')
    dias = dias_para_ler_rio(serie, publicados, hoje)
    if not dias:
        print(f'[{execucao}] fim: FALHOU')
        sys.exit(f'RIO: nenhum boletim publicado nos últimos {REPESCA_RIO_DIAS} dias')
    lidos, falhas = [], []
    for dia in dias:
        try:
            x = ler_rj(texto_pdf(rede.get(publicados[dia])))
            if x['data_cotacao'] != dia:
                raise ErroFonte(f'o PDF de {dia.isoformat()} traz {x["data_cotacao"].isoformat()} por dentro')
            if not (PRECO_MIN <= x['preco_kg'] <= PRECO_MAX):
                raise ErroFonte(f'preço fora da faixa (R$ {x["preco_kg"]})')
            serie = atualizar_serie_rio(serie, x)
            lidos.append(x)
        except (ErroFonte, ValueError) as e:
            falhas.append(f'{dia.isoformat()}: {e}')
    for f in falhas:
        print(f'[{execucao}] não lido {f}')
    if lidos:   # o que foi lido fica gravado mesmo se o mais novo falhar (a rodada ainda sai com erro)
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text('\n'.join(linhas_csv(serie)) + '\n', encoding='utf-8')
    if not lidos or lidos[-1]['data_cotacao'] != dias[-1]:
        print(f'[{execucao}] fim: FALHOU' + (f' (gravados {len(lidos)} dias repescados)' if lidos else ''))
        sys.exit(f'RIO: o boletim mais novo ({dias[-1].isoformat()}) não foi lido')
    repescados = [x['data_cotacao'].isoformat() for x in lidos[:-1]]
    x = lidos[-1]
    print(f'[{execucao}] fim: OK — Rio R$ {x["preco_kg"]:.2f} ({x["data_cotacao"].isoformat()}), série com {len(serie)} dias'
          + (f'; repescados {", ".join(repescados)}' if repescados else ''))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--seco', action='store_true', help='coleta de hoje sem gravar o CSV')
    ap.add_argument('--data', type=date.fromisoformat, help='só com --seco: coleta como se fosse este dia (ensaio)')
    ap.add_argument('--de', type=date.fromisoformat, help='modo teste: primeiro dia (Rio e Curitiba)')
    ap.add_argument('--ate', type=date.fromisoformat, help='modo teste: último dia')
    ap.add_argument('--recompor', help='AAAA-MM: mês inteiro só com fontes oficiais; CSV na saída padrão, registro no stderr')
    ap.add_argument('--so-rio', metavar='ARQUIVO', help='tarefa do PC: lê os boletins do CEASA-RJ e atualiza a série do Rio')
    args = ap.parse_args()
    if args.data and not args.seco:
        ap.error('--data só com --seco (ensaio não grava CSV)')
    execucao = uuid.uuid4().hex[:8]
    rede = Rede()

    if args.so_rio:
        print(f'[{execucao}] RIO PELO PC — início {datetime.now().isoformat(timespec="seconds")}')
        so_rio(rede, Path(args.so_rio), hoje_brasilia(), execucao)
        return

    if args.recompor:
        log = lambda s: print(s, file=sys.stderr)
        log(f'[{execucao}] RECOMPOSIÇÃO de {args.recompor} (só fontes oficiais) — início {datetime.now().isoformat(timespec="seconds")}')
        cots = recompor_mes(rede, args.recompor, log)
        print('\n'.join(linhas_csv(cots)))
        log(f'[{execucao}] fim: {len(cots)} cotações')
        return

    print(f'[{execucao}] início {datetime.now().isoformat(timespec="seconds")}')

    if args.de:
        ate = args.ate or args.de
        print(f'[{execucao}] MODO TESTE {args.de} a {ate} — só Rio e Curitiba (as 5 praças: --seco --data); nada é gravado')
        dia = args.de
        while dia <= ate:
            linha = [dia.strftime('%a %d/%m')]
            for nome, fazer in [('Rio', coletar_rj), ('Curitiba', coletar_pr)]:
                try:
                    x = fazer(rede, dia)
                    linha.append(f'{nome} R$ {x["preco_kg"]:.2f} (PDF de {x["data_cotacao"].strftime("%d/%m")})')
                except ErroFonte as e:
                    linha.append(f'{nome} — {e}')
            print('  ' + ' | '.join(linha))
            dia += timedelta(days=1)
        print(f'[{execucao}] fim do teste')
        return

    hoje = args.data or hoje_brasilia()
    if args.data:
        print(f'[{execucao}] ENSAIO como se fosse {hoje.isoformat()} — nada é gravado')
    escolhidas = escolher(coletar_tudo(rede, hoje), hoje)
    for x in escolhidas:
        print(f'  ESCOLHIDA {x["ceasa"]}: R$ {x["preco_kg"]:.2f} ({x["data_cotacao"].isoformat()}) — {x["fonte"]}')
    try:
        if len(escolhidas) < N_PRACAS:
            raise ErroGuardrail(f'só {len(escolhidas)} praças frescas (precisa de {N_PRACAS}) — uma fonte pode ter '
                                'mudado o layout ou parado de publicar.')
        anteriores = [ler_csv(a) for a in sorted(RAIZ.glob('precos_banana_prata_????-??-??.csv'))
                      if a.stem < f'precos_banana_prata_{hoje.isoformat()}']
        checar_congelamento(escolhidas, anteriores)
    except ErroGuardrail as e:
        print(f'[{execucao}] fim: FALHOU')
        sys.exit(f'GUARDRAIL: {e}')

    if args.seco:
        print(f'[{execucao}] fim: OK (seco — nada gravado)')
        return
    destino = RAIZ / f'precos_banana_prata_{hoje.isoformat()}.csv'
    destino.write_text('\n'.join(linhas_csv(escolhidas)) + '\n', encoding='utf-8')
    print(f'[{execucao}] fim: OK — {destino.name} ({len(escolhidas)} praças)')


if __name__ == '__main__':
    main()
