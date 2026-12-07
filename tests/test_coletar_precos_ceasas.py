# -*- coding: utf-8 -*-
"""Testes do coletor de fontes oficiais (09/11/2026). Rodar:
    python -I tests/test_coletar_precos_ceasas.py
As amostras em tests/fixtures/ são as páginas e PDFs REAIS de 09/11/2026 (nada fabricado);
as iscas são essas mesmas amostras com UMA coisa estragada, para provar que cada trava reprova.
"""
import sys
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / 'scripts'))
import coletar_precos_ceasas as c  # noqa: E402

FIX = RAIZ / 'tests' / 'fixtures'
HOJE = date(2026, 11, 9)


def ler(nome: str) -> str:
    # do mesmo jeito que o robô decodifica a resposta (as páginas do Scriptcase não são todas UTF-8)
    return (FIX / nome).read_bytes().decode('utf-8', 'replace')


def pdf(nome: str) -> str:
    return c.texto_pdf((FIX / nome).read_bytes())


class TestBoletimCeasaminas(unittest.TestCase):
    """Boletim diário oficial da CEASAMINAS (09/11/2026): guarda o histórico de BH por data, e a PRATA CLIM EXT preço
    comum é a mesma série do Agrolink (3,25 em outubro) e da página 'mais comum' (3,75 em 09/11)."""

    def test_le_a_prata_extra_preco_comum_com_a_data_do_boletim(self):
        x = c.ler_ceasaminas_boletim(ler('ceasaminas_boletim_bh_2026-10-30.html'))
        self.assertEqual(x['ceasa'], 'Belo Horizonte (CEASAMINAS)')
        self.assertEqual(x['preco_kg'], 3.25)
        self.assertEqual(x['data_cotacao'], date(2026, 10, 30))
        self.assertNotIn(',', x['fonte'])

    def test_endereco_do_boletim_usa_mes_dia_ano(self):
        self.assertEqual(
            c.url_boletim_ceasaminas(214, date(2026, 10, 30)),
            'https://minas1.ceasa.mg.gov.br/detec/boletim_completo/boletim_completo.php'
            '?nmgp_parms=mercod%3F%23%3F214%3F%40%3Fdata%3F%23%3F10%2F30%2F2026%3F%40%3Fnumero%3F%23%3F1%3F%40%3F')

    def test_isca_unidade_que_nao_e_kg_reprova(self):
        h = ler('ceasaminas_boletim_bh_2026-10-30.html')
        i = h.index('BANANA PRATA CLIM EXT')
        h = h[:i] + h[i:].replace('KG', 'CX', 1)
        with self.assertRaises(c.ErroFonte):
            c.ler_ceasaminas_boletim(h)

    def test_isca_sem_a_linha_da_prata_extra_reprova(self):
        with self.assertRaises(c.ErroFonte):
            c.ler_ceasaminas_boletim(ler('ceasaminas_boletim_bh_2026-10-30.html').replace('BANANA PRATA CLIM EXT', 'BANANA PRATA XXX'))

    def test_isca_pagina_de_erro_sem_data_reprova(self):
        # dia sem boletim: o site devolve "Erro ao acessar o banco de dados" — não pode virar cotação
        with self.assertRaises(c.ErroFonte):
            c.ler_ceasaminas_boletim('<html>Atenção Erro ao acessar o banco de dados</html>')

    def test_dia_sem_boletim_real_tem_data_mas_mercado_vazio_e_reprova(self):
        # 01/12/2026: a página vem com "Data: 01/12/2026" e "Mercado:" em branco, sem tabela
        with self.assertRaisesRegex(c.ErroFonte, 'sem boletim'):
            c.ler_ceasaminas_boletim(ler('ceasaminas_boletim_bh_2026-12-01_sem_boletim.html'))


class TestBoletimDiarioOutrosMercados(unittest.TestCase):
    """07/12/2026: Vitória pelo servidor da própria CEASA-ES e as reservas de MG pelo boletim de cada unidade."""

    def test_vitoria_pela_ceasa_es_com_data_pesquisada(self):
        x = c.ler_boletim_diario(ler('ceasaes_boletim_vitoria_2026-12-02.html'), 'Vitória (CEASA ES)')
        self.assertEqual((x['preco_kg'], x['data_cotacao']), (4.5, date(2026, 12, 2)))
        self.assertEqual(x['fonte'], 'CEASA-ES (boletim diário - Grande Vitória)')

    def test_uberlandia_cota_em_caixa_de_16kg_e_divide_pelo_peso(self):
        x = c.ler_boletim_diario(ler('ceasaminas_boletim_uberlandia_2026-12-03.html'), 'Uberlândia (CEASAMINAS)')
        self.assertEqual((x['preco_kg'], x['data_cotacao']), (3.44, date(2026, 12, 3)))   # 55,00 ÷ 16

    def test_isca_pagina_de_outro_mercado_reprova(self):
        # a página de Vitória não pode virar preço de BH (código de mercado trocado, por exemplo)
        with self.assertRaisesRegex(c.ErroFonte, 'mercado'):
            c.ler_boletim_diario(ler('ceasaes_boletim_vitoria_2026-12-02.html'), 'Belo Horizonte (CEASAMINAS)')

    def test_isca_caixa_sem_peso_reprova(self):
        h = ler('ceasaminas_boletim_uberlandia_2026-12-03.html')
        i = h.index('BANANA PRATA CLIM EXT')
        h = h[:i] + h[i:].replace('CX 16 KG', 'CX', 1)
        with self.assertRaises(c.ErroFonte):
            c.ler_boletim_diario(h, 'Uberlândia (CEASAMINAS)')

    def test_endereco_da_ceasa_es_e_o_servidor_dela(self):
        self.assertTrue(c.url_boletim(c.URL_ES_BOLETIM, 211, date(2026, 12, 2)).startswith(
            'http://200.198.51.71/detec/boletim_completo_es/boletim_completo_es.php?nmgp_parms=mercod%3F%23%3F211'))


class TestCeagesp(unittest.TestCase):
    """07/12/2026: São Paulo pela CEAGESP — prata de origem MG, classe PRIMEIRA (decisão do Edson), preço comum."""

    def test_le_a_prata_mg_primeira_preco_comum_com_a_data(self):
        x = c.ler_ceagesp(ler('ceagesp_frutas_2026-12-04.html'))
        self.assertEqual(x['ceasa'], 'São Paulo (CEAGESP)')
        self.assertEqual((x['preco_kg'], x['data_cotacao']), (5.57, date(2026, 12, 4)))
        self.assertNotIn(',', x['fonte'])

    def test_dia_sem_cotacao_de_frutas_reprova(self):
        with self.assertRaisesRegex(c.ErroFonte, 'sem tabela'):
            c.ler_ceagesp(ler('ceagesp_sem_cotacao_2026-12-03.html'))

    def test_isca_sem_a_prata_mg_reprova_e_nao_pega_a_de_sp(self):
        with self.assertRaises(c.ErroFonte):
            c.ler_ceagesp(ler('ceagesp_frutas_2026-12-04.html').replace('BANANA PRATA MG', 'BANANA PRATA XX'))

    def test_isca_unidade_que_nao_e_kg_reprova(self):
        h = ler('ceagesp_frutas_2026-12-04.html')
        i = h.index('BANANA PRATA MG')
        h = h[:i] + h[i:].replace('>KG<', '>CX<', 1)
        with self.assertRaises(c.ErroFonte):
            c.ler_ceagesp(h)


class TestUltimaCotacao(unittest.TestCase):
    """A CEASA não publica todo dia (BH e CEAGESP: seg/qua/sex): vale a mais nova dentro da janela de frescor."""

    def obter_de(self, publicados, chamados):
        def obter(dia):
            chamados.append(dia)
            if dia not in publicados:
                raise c.ErroFonte('sem boletim neste dia')
            return cot('Belo Horizonte (CEASAMINAS)', publicados[dia], dia)
        return obter

    def test_segunda_de_madrugada_pega_a_de_sexta_pulando_o_fim_de_semana(self):
        chamados = []
        x = c.ultima_cotacao(self.obter_de({date(2026, 12, 4): 5.0}, chamados), date(2026, 12, 7), 'BH', pausa=0)
        self.assertEqual(x['data_cotacao'], date(2026, 12, 4))
        self.assertEqual(chamados, [date(2026, 12, 7), date(2026, 12, 4)])   # sábado e domingo nem são pedidos

    def test_nada_na_janela_reprova_com_o_motivo(self):
        with self.assertRaisesRegex(c.ErroFonte, 'nenhuma cotação'):
            c.ultima_cotacao(self.obter_de({date(2026, 11, 20): 4.0}, []), date(2026, 12, 7), 'BH', pausa=0)

    def test_data_diferente_da_pedida_nao_vale(self):
        obter = lambda dia: cot('Belo Horizonte (CEASAMINAS)', 5.0, date(2026, 11, 1))
        with self.assertRaises(c.ErroFonte):
            c.ultima_cotacao(obter, date(2026, 12, 7), 'BH', pausa=0)

    def test_preco_com_texto_no_lugar_do_numero_so_perde_aquele_dia(self):
        # ponto da revisão de 07/12: um "-" no preço comum virava ValueError e derrubava a coleta do dia inteira
        def obter(dia):
            if dia == date(2026, 12, 7):
                c.num_br('-')
            return cot('Belo Horizonte (CEASAMINAS)', 5.0, dia)
        self.assertEqual(c.ultima_cotacao(obter, date(2026, 12, 7), 'BH', pausa=0)['data_cotacao'], date(2026, 12, 4))

    def test_fonte_fora_do_ar_para_na_hora(self):
        chamados = []

        def obter(dia):
            chamados.append(dia)
            raise c.ErroRede('sem resposta')
        with self.assertRaises(c.ErroRede):
            c.ultima_cotacao(obter, date(2026, 12, 7), 'BH', pausa=0)
        self.assertEqual(len(chamados), 1)


class TestRioPeloPC(unittest.TestCase):
    """09/11/2026: o site do CEASA-RJ recusa a conexão do GitHub. O PC do Edson coleta só o Rio e grava a série em
    rio/precos_rio_ceasarj.csv; o robô do GitHub usa a cotação mais nova dessa série."""
    CAB = 'ceasa,preco_kg,data_cotacao,fonte'

    def test_serie_ganha_o_dia_novo_e_nao_repete_o_mesmo_dia(self):
        serie = c.ler_serie_rio('\n'.join([self.CAB, 'Rio de Janeiro (CEASA RJ),3.0,2026-11-06,CEASA-RJ (boletim diário - modal)']))
        nova = cot('Rio de Janeiro (CEASA RJ)', 3.25, date(2026, 11, 9))
        s1 = c.atualizar_serie_rio(serie, nova)
        self.assertEqual([x['data_cotacao'] for x in s1], [date(2026, 11, 6), date(2026, 11, 9)])
        s2 = c.atualizar_serie_rio(s1, cot('Rio de Janeiro (CEASA RJ)', 3.25, date(2026, 11, 9)))
        self.assertEqual(len(s2), 2)

    def test_mesmo_dia_com_preco_corrigido_no_pdf_vale_o_mais_recente_lido(self):
        serie = [cot('Rio de Janeiro (CEASA RJ)', 3.0, date(2026, 11, 9))]
        s = c.atualizar_serie_rio(serie, cot('Rio de Janeiro (CEASA RJ)', 3.5, date(2026, 11, 9)))
        self.assertEqual([x['preco_kg'] for x in s], [3.5])

    def test_rio_do_pc_e_a_cotacao_mais_nova_da_serie(self):
        texto = '\n'.join([self.CAB, 'Rio de Janeiro (CEASA RJ),3.0,2026-11-06,CEASA-RJ (boletim diário - modal)',
                           'Rio de Janeiro (CEASA RJ),3.25,2026-11-09,CEASA-RJ (boletim diário - modal)'])
        x = c.rio_do_pc(texto)
        self.assertEqual((x['preco_kg'], x['data_cotacao']), (3.25, date(2026, 11, 9)))
        self.assertEqual(x['ceasa'], 'Rio de Janeiro (CEASA RJ)')

    def test_serie_vazia_nao_inventa_rio(self):
        self.assertIsNone(c.rio_do_pc(self.CAB))
        self.assertIsNone(c.rio_do_pc(''))

    def test_rio_do_pc_velho_cai_na_regra_de_frescor(self):
        x = c.rio_do_pc('\n'.join([self.CAB, 'Rio de Janeiro (CEASA RJ),3.0,2026-10-29,CEASA-RJ (boletim diário - modal)']))
        self.assertEqual(c.escolher([x], HOJE), [])   # 11 dias: PC desligado há tempo → reserva cobre

    def test_ensaio_em_data_passada_nao_usa_cotacao_do_futuro(self):
        texto = '\n'.join([self.CAB, 'Rio de Janeiro (CEASA RJ),3.0,2026-11-06,CEASA-RJ (boletim diário - modal)',
                           'Rio de Janeiro (CEASA RJ),3.25,2026-11-09,CEASA-RJ (boletim diário - modal)'])
        self.assertEqual(c.rio_do_pc(texto, ate=date(2026, 11, 8))['data_cotacao'], date(2026, 11, 6))

    def test_repescagem_relê_os_dias_publicados_que_faltam_e_o_mais_novo(self):
        # caso real: a CEASA-RJ publicou 18, 25 e 26/11 e o PC (desligado) não pegou
        serie = [cot('Rio de Janeiro (CEASA RJ)', 3.5, date(2026, 11, d)) for d in (17, 19, 24, 27)]
        publicados = {date(2026, 11, d) for d in (17, 18, 19, 24, 25, 26, 27)} | {date(2026, 12, 8)}
        self.assertEqual(c.dias_para_ler_rio(serie, publicados, date(2026, 11, 28)),
                         [date(2026, 11, 18), date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27)])

    def test_acha_o_indice_de_cada_ano_na_pagina_cotacao(self):
        anos = c.links_rj_anos(ler('ceasarj_cotacao_anos_2026-12-07.html'))
        self.assertEqual(anos[2026], 'https://www.rj.gov.br/ceasa/node/600')
        self.assertEqual(anos[2024], 'https://www.rj.gov.br/ceasa/node/388')   # link relativo vira endereço completo
        self.assertEqual(sorted(anos), [2022, 2023, 2024, 2025, 2026])

    def test_virada_do_ano_sem_indice_novo_ainda_le_dezembro(self):
        # 02/01/2027: a CEASA-RJ ainda não publicou o índice de 2027 — a repescagem de dezembro não pode parar
        pagina_cot = '<a href="https://www.rj.gov.br/ceasa/node/600">2026</a>'
        indice_2026 = '<a href="/ceasa/node/700"><strong>Dezembro</strong></a>'
        dezembro = '<a href="/sites/ceasa/files/BOLETIM 30 12 2026.pdf">30/12</a>'
        paginas = {c.URL_RJ_COTACAO: pagina_cot, 'https://www.rj.gov.br/ceasa/node/600': indice_2026,
                   'https://www.rj.gov.br/ceasa/node/700': dezembro}
        rede = type('RedeFalsa', (), {'get': lambda self, url: paginas[url].encode()})()
        avisos = []
        links = c.links_rj_periodo(rede, date(2026, 12, 2), date(2027, 1, 2), log=avisos.append)
        self.assertEqual(list(links), [date(2026, 12, 30)])
        self.assertTrue(any('2027' in a for a in avisos))

    def test_pagina_cotacao_fora_do_ar_usa_o_endereco_fixo(self):
        # ponto da revisão de 07/12: a página "Cotação" com erro não pode parar o Rio enquanto o índice fixo responde
        indice_2026 = '<a href="/ceasa/node/700"><strong>Dezembro</strong></a>'
        dezembro = '<a href="/sites/ceasa/files/BOLETIM 04 12 2026.pdf">04/12</a>'
        paginas = {c.RJ_INDICE_ANO[2026]: indice_2026, 'https://www.rj.gov.br/ceasa/node/700': dezembro}

        def get(self, url):
            if url == c.URL_RJ_COTACAO:
                raise c.ErroRede('404')
            return paginas[url].encode()
        rede = type('RedeFalsa', (), {'get': get})()
        avisos = []
        links = c.links_rj_periodo(rede, date(2026, 12, 1), date(2026, 12, 7), log=avisos.append)
        self.assertEqual(list(links), [date(2026, 12, 4)])
        self.assertTrue(any('não abriu' in a for a in avisos))

    def test_link_do_ano_com_negrito_dentro_tambem_e_achado(self):
        self.assertEqual(c.links_rj_anos('<a href="/ceasa/node/900"><strong>2027</strong></a>'),
                         {2027: 'https://www.rj.gov.br/ceasa/node/900'})

    def test_isca_link_vazio_antes_do_ano_nao_rouba_o_endereco(self):
        html = '<a href="/ceasa/node/111"><img src="x.png"></a><a href="https://www.rj.gov.br/ceasa/node/600">2026</a>'
        self.assertEqual(c.links_rj_anos(html), {2026: 'https://www.rj.gov.br/ceasa/node/600'})

    def test_periodo_sem_nenhum_boletim_reprova(self):
        paginas = {c.URL_RJ_COTACAO: '<a href="https://www.rj.gov.br/ceasa/node/600">2026</a>',
                   'https://www.rj.gov.br/ceasa/node/600': ''}
        rede = type('RedeFalsa', (), {'get': lambda self, url: paginas[url].encode()})()
        with self.assertRaises(c.ErroFonte):
            c.links_rj_periodo(rede, date(2026, 12, 2), date(2026, 12, 7), log=lambda s: None)

    def test_repescagem_com_serie_em_dia_so_relê_o_mais_novo(self):
        serie = [cot('Rio de Janeiro (CEASA RJ)', 3.5, date(2026, 11, d)) for d in (26, 27)]
        self.assertEqual(c.dias_para_ler_rio(serie, {date(2026, 11, 26), date(2026, 11, 27)}, date(2026, 11, 28)),
                         [date(2026, 11, 27)])


class TestRio(unittest.TestCase):
    def test_pdf_real_modal_60_na_caixa_de_20kg_vira_3_reais(self):
        x = c.ler_rj(pdf('ceasarj_2026-11-09.pdf'))
        self.assertEqual(x['ceasa'], 'Rio de Janeiro (CEASA RJ)')
        self.assertEqual(x['preco_kg'], 3.0)
        self.assertEqual(x['data_cotacao'], date(2026, 11, 9))

    def test_isca_caixa_de_outro_peso_reprova(self):
        t = pdf('ceasarj_2026-11-09.pdf').replace('BANANA PRATA Extra Cx 20 kg', 'BANANA PRATA Extra Cx 18 kg')
        with self.assertRaises(c.ErroFonte):
            c.ler_rj(t)

    def test_isca_sem_a_linha_da_prata_reprova(self):
        t = pdf('ceasarj_2026-11-09.pdf').replace('BANANA PRATA', 'BANANA XXXXX')
        with self.assertRaises(c.ErroFonte):
            c.ler_rj(t)

    def test_isca_sem_data_reprova(self):
        t = pdf('ceasarj_2026-11-09.pdf').replace('09/11/2026', 'xx/xx/xxxx')
        with self.assertRaises(c.ErroFonte):
            c.ler_rj(t)


class TestCuritiba(unittest.TestCase):
    def test_pdf_real_mais_comum_80_na_caixa_de_20kg_vira_4_reais(self):
        x = c.ler_pr_curitiba(pdf('ceasapr_curitiba_2026-11-09.pdf'))
        self.assertEqual(x['ceasa'], 'Curitiba (CEASA PR)')
        self.assertEqual(x['preco_kg'], 4.0)
        self.assertEqual(x['data_cotacao'], date(2026, 11, 9))

    def test_isca_pdf_de_outro_mercado_reprova(self):
        t = pdf('ceasapr_curitiba_2026-11-09.pdf').replace('CEASA - CURITIBA', 'CEASA - MARINGA')
        with self.assertRaises(c.ErroFonte):
            c.ler_pr_curitiba(t)

    def test_isca_caixa_de_outro_peso_reprova(self):
        t = pdf('ceasapr_curitiba_2026-11-09.pdf').replace('PRATA cx 20 kg', 'PRATA cx 13kg')
        with self.assertRaises(c.ErroFonte):
            c.ler_pr_curitiba(t)

    def test_prata_so_vale_dentro_do_bloco_banana(self):
        # "PRATA" fora do bloco BANANA (ex.: outro produto) não pode ser lido como banana
        t = pdf('ceasapr_curitiba_2026-11-09.pdf').replace('\nBANANA\n', '\nBANANAS IMPORTADAS\n')
        with self.assertRaises(c.ErroFonte):
            c.ler_pr_curitiba(t)


class TestLinks(unittest.TestCase):
    def test_rj_acha_o_pdf_de_cada_dia_inclusive_com_sufixo(self):
        html = ('<a href="/ceasa/sites/default/files/arquivos_paginas/Boletim%20di%C3%A1rio%20de%20pre%C3%A7os%20%2009%2011%202026.pdf">x</a>'
                '<a href="/ceasa/sites/default/files/arquivos_paginas/Boletim%20di%C3%A1rio%20de%20pre%C3%A7os%20%2003%2011%202026_0.pdf">y</a>')
        links = c.links_rj(html)
        self.assertEqual(sorted(links), [date(2026, 11, 3), date(2026, 11, 9)])
        self.assertTrue(links[date(2026, 11, 3)].startswith('https://www.rj.gov.br/ceasa/sites/'))

    def test_pr_acha_so_os_pdfs_de_curitiba(self):
        html = ('<a href="https://www.ceasa.pr.gov.br/sites/ceasa/arquivos_restritos/files/documento/2026-11/cotacaopdf09112026.pdf">c</a>'
                '<a href="/sites/ceasa/arquivos_restritos/files/documento/2026-10/cotacaopdf02102026_0.pdf">c2</a>'
                '<a href="https://www.ceasa.pr.gov.br/sites/ceasa/arquivos_restritos/files/documento/2026-11/manovembro_09112026.pdf">maringa</a>')
        links = c.links_pr(html)
        self.assertEqual(sorted(links), [date(2026, 10, 2), date(2026, 11, 9)])
        self.assertTrue(links[date(2026, 10, 2)].startswith('https://www.ceasa.pr.gov.br/sites/'))


def cot(ceasa, preco, dia):
    return {'ceasa': ceasa, 'preco_kg': preco, 'data_cotacao': dia, 'fonte': 'x'}


class TestEscolha(unittest.TestCase):
    TODAS = [cot('Juiz de Fora (CEASAMINAS)', 3.33, date(2026, 11, 2)),
             cot('Vitória (CEASA ES)', 4.67, date(2026, 11, 6)),
             cot('Curitiba (CEASA PR)', 4.0, date(2026, 11, 9)),
             cot('Rio de Janeiro (CEASA RJ)', 3.0, date(2026, 11, 9)),
             cot('São Paulo (CEAGESP)', 3.75, date(2026, 11, 4)),
             cot('Belo Horizonte (CEASAMINAS)', 3.75, date(2026, 11, 9)),
             cot('Uberlândia (CEASAMINAS)', 3.13, date(2026, 11, 5))]

    def test_cinco_pela_prioridade(self):
        nomes = [x['ceasa'] for x in c.escolher(self.TODAS, HOJE)]
        self.assertEqual(nomes, ['Belo Horizonte (CEASAMINAS)', 'São Paulo (CEAGESP)', 'Rio de Janeiro (CEASA RJ)',
                                 'Curitiba (CEASA PR)', 'Vitória (CEASA ES)'])

    def test_reserva_entra_quando_falta_uma(self):
        sem_curitiba = [x for x in self.TODAS if not x['ceasa'].startswith('Curitiba')]
        nomes = [x['ceasa'] for x in c.escolher(sem_curitiba, HOJE)]
        self.assertEqual(len(nomes), 5)
        self.assertIn('Uberlândia (CEASAMINAS)', nomes)

    def test_cotacao_velha_e_preco_fora_da_faixa_ficam_de_fora(self):
        cots = [cot('Belo Horizonte (CEASAMINAS)', 3.75, date(2026, 10, 30)),   # 10 dias
                cot('São Paulo (CEAGESP)', 37.5, date(2026, 11, 4))]            # vírgula perdida
        self.assertEqual(c.escolher(cots, HOJE), [])

    def test_o_mesmo_dia_pode_ter_duas_leituras_da_mesma_praca_vale_a_mais_nova(self):
        cots = [cot('Rio de Janeiro (CEASA RJ)', 3.0, date(2026, 11, 6)),
                cot('Rio de Janeiro (CEASA RJ)', 3.25, date(2026, 11, 9))]
        self.assertEqual(c.escolher(cots, HOJE)[0]['preco_kg'], 3.25)

    def test_nomes_sao_os_que_o_boletim_espera(self):
        # o boletim casa praças pelo nome (variação semanal, preferência BH/SP/Campinas) — nome novo quebra tudo
        esperados = {'Belo Horizonte (CEASAMINAS)', 'São Paulo (CEAGESP)', 'Rio de Janeiro (CEASA RJ)',
                     'Curitiba (CEASA PR)', 'Vitória (CEASA ES)', 'Uberlândia (CEASAMINAS)', 'Juiz de Fora (CEASAMINAS)'}
        self.assertEqual({nome for nome in c.PRIORIDADE}, esperados)


class TestCongelamento(unittest.TestCase):
    def vetor(self, dia):
        return [{'ceasa': 'A', 'preco_kg': 3.0, 'data_cotacao': dia}, {'ceasa': 'B', 'preco_kg': 4.0, 'data_cotacao': dia}]

    def test_mesmos_precos_e_mesmas_datas_por_5_arquivos_e_fonte_parada(self):
        anteriores = [self.vetor(date(2026, 11, 2))] * 5
        with self.assertRaises(c.ErroGuardrail):
            c.checar_congelamento(self.vetor(date(2026, 11, 2)), anteriores)

    def test_mesmos_precos_com_datas_andando_e_mercado_estavel_nao_alarme(self):
        anteriores = [self.vetor(date(2026, 11, d)) for d in (2, 3, 4, 5, 6)]
        c.checar_congelamento(self.vetor(date(2026, 11, 9)), anteriores)  # não levanta

    def test_poucos_arquivos_anteriores_nao_julga(self):
        c.checar_congelamento(self.vetor(date(2026, 11, 2)), [self.vetor(date(2026, 11, 2))] * 2)


class TestCsv(unittest.TestCase):
    def test_nenhuma_fonte_tem_virgula(self):
        # o boletim lê o CSV com split(',') simples (parsePrecosCsv): vírgula na fonte viraria aspas no rodapé
        fontes = [c.ler_rj(pdf('ceasarj_2026-11-09.pdf'))['fonte'],
                  c.ler_ceasaminas_boletim(ler('ceasaminas_boletim_bh_2026-10-30.html'))['fonte'],
                  c.ler_pr_curitiba(pdf('ceasapr_curitiba_2026-11-09.pdf'))['fonte'],
                  c.ler_ceagesp(ler('ceagesp_frutas_2026-12-04.html'))['fonte'],
                  *[f for *_, f in c.MERCADOS_BOLETIM.values()]]
        for f in fontes:
            self.assertNotIn(',', f)
            self.assertNotIn('"', '\n'.join(c.linhas_csv([cot('Rio de Janeiro (CEASA RJ)', 3.0, date(2026, 11, 9)) | {'fonte': f}])))

    def test_formato_igual_ao_que_o_boletim_le(self):
        linhas = c.linhas_csv([cot('Rio de Janeiro (CEASA RJ)', 3.0, date(2026, 11, 9))])
        self.assertEqual(linhas, ['ceasa,preco_kg,data_cotacao,fonte', 'Rio de Janeiro (CEASA RJ),3.0,2026-11-09,x'])


if __name__ == '__main__':
    unittest.main(verbosity=1)
