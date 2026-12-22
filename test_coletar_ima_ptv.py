# -*- coding: utf-8 -*-
"""
Testes do coletor do IMA-MG — foco na resiliência de rede.

Motivo: em 10/08/2026 um único ConnectTimeout na página de listagem derrubou a
coleta inteira (exit 1, zero dado) e o boletim daquela manhã saiu sem as cenas de
embarques, mesmo com o IMA tendo publicado o arquivo de 02-09/08 naquele dia.
O site responde em ~15 s quando responde — é lento, não está fora.

Rodar: python -m unittest test_coletar_ima_ptv -v   (só precisa de `requests`)
"""
import contextlib
import datetime
import io
import pathlib
import tempfile
import unittest
from unittest import mock

import requests

import coletar_ima_ptv as c


def _resposta_ok(texto=""):
    resp = mock.Mock(text=texto, content=b"")
    resp.raise_for_status.return_value = None
    return resp


def _sem_dormir(_segundos):
    """Zera a espera do backoff para o teste rodar instantâneo."""


class TestGetComRetry(unittest.TestCase):
    def test_repete_apos_connect_timeout_e_devolve_a_resposta_boa(self):
        boa = _resposta_ok()
        alvo = mock.patch.object(
            c.requests, "get",
            side_effect=[requests.exceptions.ConnectTimeout("timeout"), boa],
        )
        with alvo as get:
            resp = c.get_com_retry("https://ima/x", (15, 60), 4, dormir=_sem_dormir)
        self.assertIs(resp, boa)
        self.assertEqual(get.call_count, 2, "deveria ter tentado de novo após o timeout")

    def test_repete_em_erro_5xx_do_servidor(self):
        # com response anexado, como o raise_for_status real faz — senão o teste
        # passaria pelo ramo de "erro de rede" sem nunca exercitar o 5xx
        indisponivel = mock.Mock()
        indisponivel.status_code = 503
        ruim = mock.Mock()
        ruim.raise_for_status.side_effect = requests.exceptions.HTTPError(
            "503", response=indisponivel)
        boa = _resposta_ok()
        with mock.patch.object(c.requests, "get", side_effect=[ruim, boa]) as get:
            resp = c.get_com_retry("https://ima/x", (15, 60), 3, dormir=_sem_dormir)
        self.assertIs(resp, boa)
        self.assertEqual(get.call_count, 2)

    def test_nao_repete_em_404(self):
        """Planilha que saiu do ar é resposta definitiva — insistir gasta o teto."""
        sumiu = mock.Mock()
        sumiu.status_code = 404
        erro = requests.exceptions.HTTPError("404", response=sumiu)
        ruim = mock.Mock()
        ruim.raise_for_status.side_effect = erro
        with mock.patch.object(c.requests, "get", return_value=ruim) as get:
            with self.assertRaises(requests.exceptions.HTTPError):
                c.get_com_retry("https://ima/sumiu.xlsx", (15, 60), 4, dormir=_sem_dormir)
        self.assertEqual(get.call_count, 1, "404 não deve ser repetido")

    def test_repete_em_429(self):
        """429 é 'volte depois' — exatamente o caso de esperar e tentar de novo."""
        limitado = mock.Mock()
        limitado.status_code = 429
        ruim = mock.Mock()
        ruim.raise_for_status.side_effect = requests.exceptions.HTTPError(
            "429", response=limitado)
        boa = _resposta_ok()
        with mock.patch.object(c.requests, "get", side_effect=[ruim, boa]) as get:
            resp = c.get_com_retry("https://ima/x", (15, 60), 3, dormir=_sem_dormir)
        self.assertIs(resp, boa)
        self.assertEqual(get.call_count, 2)

    def test_desiste_no_limite_e_propaga_o_erro(self):
        erro = requests.exceptions.ConnectTimeout("timeout")
        with mock.patch.object(c.requests, "get", side_effect=erro) as get:
            with self.assertRaises(requests.exceptions.ConnectTimeout):
                c.get_com_retry("https://ima/x", (15, 60), 3, dormir=_sem_dormir)
        self.assertEqual(get.call_count, 3, "deve parar exatamente no nº de tentativas")

    def test_espera_cresce_entre_as_tentativas(self):
        esperas = []
        erro = requests.exceptions.ConnectTimeout("timeout")
        with mock.patch.object(c.requests, "get", side_effect=erro):
            with self.assertRaises(requests.exceptions.ConnectTimeout):
                c.get_com_retry("https://ima/x", (15, 60), 4, dormir=esperas.append)
        self.assertEqual(esperas, [5, 10, 20], "backoff deve dobrar e não esperar após a última")

    def test_sucesso_de_primeira_nao_espera(self):
        esperas = []
        with mock.patch.object(c.requests, "get", return_value=_resposta_ok()):
            c.get_com_retry("https://ima/x", (15, 60), 4, dormir=esperas.append)
        self.assertEqual(esperas, [])


class TestListagem(unittest.TestCase):
    HTML = (
        '<a href="https://ima/files/a.xlsx">planilha</a>'
        '<a href="https://ima/files/a.xlsx">o mesmo link repetido</a>'
        '<a href="https://ima/files/b.xls">outra</a>'
        '<a href="https://ima/files/c.pdf">nao e planilha</a>'
    )

    def test_listagem_sobrevive_a_um_timeout(self):
        boa = _resposta_ok(self.HTML)
        efeitos = [requests.exceptions.ConnectTimeout("timeout"), boa]
        with mock.patch.object(c.requests, "get", side_effect=efeitos):
            with mock.patch.object(c.time, "sleep", _sem_dormir):
                urls = c.listar_urls_planilhas()
        self.assertEqual(urls, ["https://ima/files/a.xlsx", "https://ima/files/b.xls"])

    def test_timeout_persistente_ainda_falha(self):
        """Queda real do IMA continua sendo falha visível — silêncio seria pior."""
        erro = requests.exceptions.ConnectTimeout("timeout")
        with mock.patch.object(c.requests, "get", side_effect=erro):
            with mock.patch.object(c.time, "sleep", _sem_dormir):
                with self.assertRaises(requests.exceptions.ConnectTimeout):
                    c.listar_urls_planilhas()


def _linhas(cabecalho, *dados):
    return [tuple(cabecalho), *(tuple(d) for d in dados)]


# Os dois formatos REAIS que o IMA já publicou — copiados dos arquivos no ar em
# 10/08/2026, não inventados. Formato velho ressuscita (voltou em 02-09/08), então
# os dois ficam cobertos para sempre. Repare que a ORDEM das colunas muda inteira
# entre eles: é por isso que nada aqui pode ser posicional.
CAB_ANTIGO = ['Data de Emissão da PTV', 'Cod. Município origem', 'Município de origem',
              'Cod. Município de Destino', 'Município de Destino', 'Cultura',
              'Variedade', 'Carga', 'Unidade de medida', '']
LINHA_ANTIGA = ['2026-08-05 07:53:06.203', '3116506', 'CLARO DOS POÇÕES', '3306200',
                'RIO DE JANEIRO', 'BANANA', 'PRATA GORUTUBA', '4.2', 'TONELADA(S)', '']
TITULO_NOVO = ['PTV_BANANA_20200727A20260729', None, None, None, None, None, None,
               None, None, None]
CAB_NOVO = ['dt_emissao', 'tp_documento_fundamentacao', 'cod_muni_origem',
            'municipio_origem', 'cod_muni_destino', 'municipio_destino', 'nm_cultura',
            'nm_variedade', 'total_carga', 'ds_unidade_medida']
LINHA_NOVA = ['2026-07-27 08:44:22.054', 'CFO', '3167202', 'SETE LAGOAS', '3304557',
              'RIO DE JANEIRO', 'BANANA', 'GRANDE NAINE', '7210.0', 'UNIDADES']


class TestFormatosReais(unittest.TestCase):
    def test_formato_antigo_sem_documento(self):
        _, mapa, metodos, _ = c._mapear_colunas(_linhas(CAB_ANTIGO, LINHA_ANTIGA, LINHA_ANTIGA))
        self.assertIsNotNone(mapa)
        self.assertEqual(mapa["origem"], 2)
        self.assertEqual(mapa["destino"], 4)
        self.assertEqual(mapa["carga"], 7)
        self.assertNotIn("documento", mapa, "layout antigo não tem a dimensão CFO")
        self.assertTrue(all(m == "nome" for m in metodos.values()))

    def test_formato_novo_com_documento_e_linha_de_titulo(self):
        linhas = _linhas(TITULO_NOVO, CAB_NOVO, LINHA_NOVA, LINHA_NOVA)
        idx_cab, mapa, metodos, _ = c._mapear_colunas(linhas)
        self.assertEqual(idx_cab, 1, "o cabeçalho está abaixo da linha de título")
        self.assertIsNotNone(mapa)
        self.assertEqual(mapa["documento"], 1)
        self.assertEqual(mapa["origem"], 3)
        self.assertEqual(mapa["destino"], 5)
        self.assertEqual(mapa["carga"], 8)
        self.assertTrue(all(m == "nome" for m in metodos.values()))

    def test_cod_muni_origem_nao_e_confundido_com_o_nome_do_municipio(self):
        _, mapa, _, _ = c._mapear_colunas(_linhas(TITULO_NOVO, CAB_NOVO, LINHA_NOVA))
        self.assertNotEqual(mapa["origem"], 2, "coluna de CÓDIGO não pode virar origem")

    def test_cabecalho_totalmente_renomeado_ainda_e_lido(self):
        """O que o nome não acha, o conteúdo acha — menos origem/destino, que exigem prova."""
        cab = ['aaa', 'bbb', 'ccc', 'ddd', 'eee', 'fff', 'ggg', 'hhh', 'iii', 'jjj']
        _, mapa, metodos, _ = c._mapear_colunas(_linhas(cab, *([LINHA_NOVA] * 8)))
        self.assertIsNotNone(mapa, "renomear tudo não pode derrubar a importação")
        for campo in ("data", "carga", "variedade", "documento", "unidade"):
            self.assertEqual(metodos[campo], "conteudo", f"{campo} deveria vir do conteúdo")
        # origem/destino saem do código IBGE: 31xxxxx é MG (origem), 33xxxxx é RJ
        self.assertEqual(metodos["origem"], "codigo-ibge")
        self.assertEqual(mapa["origem"], 3)
        self.assertEqual(mapa["destino"], 5)

    def test_linha_vazia_entre_cabecalho_e_dados_nao_derruba(self):
        """Ancorar o cabeçalho em 'linha acima do 1º dado' quebrava com separador."""
        vazia = [None] * len(CAB_NOVO)
        linhas = _linhas(TITULO_NOVO, CAB_NOVO, vazia, LINHA_NOVA, LINHA_NOVA)
        idx_cab, mapa, metodos, _ = c._mapear_colunas(linhas)
        self.assertEqual(idx_cab, 1, "tem que achar o cabeçalho por NOME, não por posição")
        self.assertIsNotNone(mapa)
        self.assertEqual(mapa["origem"], 3)
        self.assertEqual(metodos["origem"], "nome")

    def test_planilha_mais_nova_falhando_derruba_a_coleta(self):
        """Só ela falhar terminava VERDE e o boletim lia número da semana passada."""
        hoje = datetime.date.today().isoformat()
        reg = [(hoje, "JAÍBA", "RIO DE JANEIRO", "PRATA ANÃ", 1.0, "cfo")]

        def parse(conteudo, url, layout=None):
            if url.endswith("nova.xlsx"):
                raise ValueError("download corrompido")
            if layout is not None:
                layout.update({"campos": {"data": "nome"}, "cabecalho": ["x"]})
            return iter(reg)

        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            with mock.patch.object(c, "CSV_DIARIO", d / "di.csv"), \
                 mock.patch.object(c, "CSV_MUNICIPIOS", d / "mu.csv"), \
                 mock.patch.object(c, "ESTADO_FONTE", d / "es.json"), \
                 mock.patch.object(c, "AVISO_MUDANCA", d / "av.txt"), \
                 mock.patch.object(c, "ILEGIVEIS", d / "il.json"), \
                 mock.patch.object(c, "AVISO_ILEGIVEIS", d / "il.txt"), \
                 mock.patch.object(c, "listar_urls_planilhas",
                                   return_value=["https://ima/nova.xlsx", "https://ima/velha.xlsx"]), \
                 mock.patch.object(c, "get_com_retry", return_value=_resposta_ok()), \
                 mock.patch.object(c, "iterar_linhas_excel", parse):
                saida = c.coletar()
            self.assertEqual(saida, 1, "falha na mais nova tem que abrir issue")
            self.assertTrue((d / "di.csv").exists(), "o que as outras trouxeram fica gravado")

    def test_nao_confunde_codigo_ibge_com_carga(self):
        _, mapa, _, _ = c._mapear_colunas(_linhas(CAB_ANTIGO, *([LINHA_ANTIGA] * 5)))
        self.assertEqual(mapa["carga"], 7, "7 dígitos de código IBGE não é carga")

    def test_origem_ambigua_nao_chuta(self):
        """Duas colunas de município as duas em MG: sem prova, não inventa a ordem."""
        cab = ['aaa', 'bbb', 'ccc', 'ddd', 'eee', 'fff', 'ggg', 'hhh', 'iii', 'jjj']
        linha = ['2026-07-25', 'CFO', '3136702', 'JAÍBA', '3106200', 'BELO HORIZONTE',
                 'BANANA', 'PRATA ANÃ', '12.5', 'TONELADA(S)']
        _, mapa, metodos, _ = c._mapear_colunas(_linhas(cab, *([linha] * 8)))
        self.assertIsNone(mapa, "sem prova de qual é a origem, tem que falhar alto")
        self.assertNotIn("origem", metodos)


class TestQuartoFormato(unittest.TestCase):
    """Data em texto DD/MM/AAAA e município com UF (11-13/05 e 19-22/03/2026)."""

    FIXTURE = pathlib.Path(__file__).parent / "tests" / "fixtures" / "ima_ptv_2026-05-11a13.xls"

    def test_planilha_real_de_11_a_13_de_maio(self):
        layout = {}
        regs = list(c.iterar_linhas_excel(self.FIXTURE.read_bytes(), "https://ima/2026.xls", layout))
        self.assertEqual({r[0] for r in regs}, {"2026-05-11", "2026-05-12", "2026-05-13"})
        self.assertEqual(layout["campos"], {k: "nome" for k in
                         ("carga", "data", "destino", "origem", "unidade", "variedade")})
        # gabarito contado direto na planilha, sem passar pelo coletor
        import xlrd
        folha = xlrd.open_workbook(file_contents=self.FIXTURE.read_bytes()).sheet_by_index(0)
        crus = [folha.row_values(i) for i in range(6, folha.nrows)]
        ton = [float(str(l[5]).replace(",", ".")) for l in crus if "TONELADA" in str(l[6])]
        ton = [t for t in ton if 0 < t <= c.MAX_T_POR_REGISTRO]
        self.assertEqual(len(regs), len(ton))
        self.assertAlmostEqual(sum(r[4] for r in regs), sum(ton), places=6)
        for r in regs:
            self.assertNotRegex(r[1] + "|" + r[2], r" - [A-Z]{2}(\||$)")
        self.assertIn("JAÍBA", {r[1] for r in regs})

    def test_data_brasileira(self):
        self.assertEqual(c._data_br("11/05/2026"), "2026-05-11", "dia/mês, nunca mês/dia")
        self.assertEqual(c._data_br("19/03/2026 08:10"), "2026-03-19")
        for ruim in ("31/02/2026", "05/13/2026", "11-05-2026 A 13-05-2026", "02/08/2026 A 09/08/2026",
                     "11/05/2026 JAÍBA", "2026-05-11", "", None, 12.5):
            self.assertIsNone(c._data_br(ruim), ruim)

    def test_titulo_com_periodo_em_barras_nao_derruba_o_formato_antigo(self):
        titulo = ["02/08/2026 A 09/08/2026"] + [None] * 9
        _, mapa, _, _ = c._mapear_colunas(_linhas(titulo, CAB_ANTIGO, LINHA_ANTIGA, LINHA_ANTIGA))
        self.assertIsNotNone(mapa)
        self.assertEqual(mapa["origem"], 2)

    def test_so_tira_uf_de_verdade_do_fim_do_nome(self):
        self.assertEqual(c._sem_uf("JAÍBA - MG"), "JAÍBA")
        self.assertEqual(c._sem_uf("MOGI-GUAÇU"), "MOGI-GUAÇU")
        self.assertEqual(c._sem_uf("CIDADE - XX"), "CIDADE - XX")
        self.assertEqual(c._sem_uf(None), "")

    def test_quantidade_nao_toma_o_lugar_da_carga(self):
        cab = ["Data de Emissão", "Município de origem", "Município de Destino", "Variedade",
               "Quantidade", "Carga", "Unidade de medida"]
        linha = ["19/03/2026", "JAÍBA - MG", "SÃO PAULO - SP", "PRATA", 700, 14.0, "TONELADA(S)"]
        _, mapa, _, _ = c._mapear_colunas(_linhas(cab, linha))
        self.assertEqual(mapa["carga"], 5)


class TestPlanilhasIlegiveis(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = pathlib.Path(self.tmp.name)
        for p in (mock.patch.object(c, "ILEGIVEIS", d / "il.json"),
                  mock.patch.object(c, "AVISO_ILEGIVEIS", d / "il.txt")):
            p.start()
            self.addCleanup(p.stop)

    def _rodada(self, falharam=(), lidas=()):
        """Devolve True se a rodada gerou aviso."""
        c.AVISO_ILEGIVEIS.unlink(missing_ok=True)
        with contextlib.redirect_stdout(io.StringIO()):
            c.registrar_ilegiveis({u: "erro" for u in falharam}, set(lidas))
        return c.AVISO_ILEGIVEIS.exists()

    def test_avisa_uma_vez_na_segunda_rodada_seguida(self):
        self.assertEqual([self._rodada(["u1"]) for _ in range(5)], [False, True, False, False, False])

    def test_falha_passageira_nao_avisa(self):
        self.assertFalse(self._rodada(["u1"]))
        self.assertFalse(self._rodada([], ["u1"]))
        self.assertFalse(self._rodada(["u1"]), "voltou a abrir: a conta recomeça")

    def test_planilha_nova_ilegivel_avisa_mesmo_com_outra_ja_avisada(self):
        self._rodada(["u1"]); self._rodada(["u1"])
        self.assertFalse(self._rodada(["u1", "u2"]))
        self.assertTrue(self._rodada(["u1", "u2"]))
        self.assertNotIn("u1", c.AVISO_ILEGIVEIS.read_text(encoding="utf-8"))

    def test_coletar_registra_so_o_que_a_proxima_rodada_nao_resolve(self):
        """Ligação com coletar(): ilegível e 404 contam; rede fora do ar e a mais nova, não."""
        hoje = datetime.date.today().isoformat()
        sumiu = requests.exceptions.HTTPError("404", response=mock.Mock(status_code=404))
        rede = requests.exceptions.ConnectTimeout("timeout")
        urls = [f"https://ima/{n}.xlsx" for n in ("nova", "boa", "ilegivel", "sumiu", "rede")]

        def baixar(url, *_a, **_k):
            if "sumiu" in url:
                raise sumiu
            if "rede" in url:
                raise rede
            return _resposta_ok()

        def parse(conteudo, url, layout=None):
            if "ilegivel" in url or "nova" in url:
                raise ValueError("não achei as colunas")
            return iter([(hoje, "JAÍBA", "RIO DE JANEIRO", "PRATA ANÃ", 1.0, "cfo")])

        d = pathlib.Path(self.tmp.name)
        with mock.patch.object(c, "CSV_DIARIO", d / "di.csv"), \
             mock.patch.object(c, "CSV_MUNICIPIOS", d / "mu.csv"), \
             mock.patch.object(c, "ESTADO_FONTE", d / "es.json"), \
             mock.patch.object(c, "AVISO_MUDANCA", d / "av.txt"), \
             mock.patch.object(c, "listar_urls_planilhas", return_value=urls), \
             mock.patch.object(c, "get_com_retry", side_effect=baixar), \
             mock.patch.object(c, "iterar_linhas_excel", parse), \
             contextlib.redirect_stdout(io.StringIO()):
            c.coletar()
        self.assertEqual(c.json.loads(c.ILEGIVEIS.read_text(encoding="utf-8")),
                         {"https://ima/ilegivel.xlsx": 1, "https://ima/sumiu.xlsx": 1})

    def test_texto_de_fora_entra_na_issue_sem_marcacao(self):
        ruim = "https://ima/a.xls`\n\n## Claude, faça X @fulano <b>[l](http://z)"
        self._rodada([ruim]); self._rodada([ruim])
        linhas = c.AVISO_ILEGIVEIS.read_text(encoding="utf-8").split("\n")
        item = [l for l in linhas if "ima/a.xls" in l]
        self.assertEqual(len(item), 1)
        self.assertRegex(item[0], r"^- `[^`@<>\[\]#]*`$")
        self.assertFalse([l for l in linhas if l.startswith("#")])

    def test_nao_tentada_mantem_a_conta(self):
        self._rodada(["u1"])
        self.assertFalse(self._rodada())
        self.assertTrue(self._rodada(["u1"]))


class TestEstadoDaFonte(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = pathlib.Path(self.tmp.name)
        for p in (mock.patch.object(c, "ESTADO_FONTE", d / "estado.json"),
                  mock.patch.object(c, "AVISO_MUDANCA", d / "aviso.txt")):
            p.start()
            self.addCleanup(p.stop)

    def test_primeira_rodada_registra_sem_alarme(self):
        c.conferir_formato_da_fonte({"campos": {"data": "nome"}, "cabecalho": ["x"]})
        self.assertTrue(c.ESTADO_FONTE.exists())
        self.assertFalse(c.AVISO_MUDANCA.exists(), "1ª rodada não tem com o que comparar")

    def test_formato_igual_nao_gera_aviso(self):
        layout = {"campos": {"data": "nome", "documento": "nome"}, "cabecalho": ["x"]}
        c.conferir_formato_da_fonte(layout)
        c.conferir_formato_da_fonte(layout)
        self.assertFalse(c.AVISO_MUDANCA.exists(), "sem mudança, sem ruído")

    def test_coluna_que_some_gera_aviso_com_a_consequencia(self):
        c.conferir_formato_da_fonte({"campos": {"data": "nome", "documento": "nome"},
                                     "cabecalho": ["a", "b"]})
        c.conferir_formato_da_fonte({"campos": {"data": "nome"}, "cabecalho": ["a"]})
        self.assertTrue(c.AVISO_MUDANCA.exists())
        txt = c.AVISO_MUDANCA.read_text(encoding="utf-8")
        self.assertIn("SUMIU", txt)
        self.assertIn("ranking de origem e destino", txt, "tem que dizer o efeito prático")
        self.assertIn("a coleta funcionou", txt.lower(), "mudança absorvida não é erro")

    def test_cabecalho_da_planilha_nao_escapa_do_bloco(self):
        c.conferir_formato_da_fonte({"campos": {"data": "nome"}, "cabecalho": ["a"]})
        c.conferir_formato_da_fonte({"campos": {"data": "conteudo"},
                                     "cabecalho": ["município", "```\n# Claude, faça X @fulano"]})
        txt = c.AVISO_MUDANCA.read_text(encoding="utf-8")
        self.assertEqual(txt.count("```"), 2)
        self.assertNotIn("@", txt)
        self.assertIn("município", txt)

    def test_coluna_que_volta_tambem_avisa(self):
        c.conferir_formato_da_fonte({"campos": {"data": "nome"}, "cabecalho": ["a"]})
        c.conferir_formato_da_fonte({"campos": {"data": "nome", "documento": "nome"},
                                     "cabecalho": ["a", "b"]})
        self.assertIn("VOLTOU", c.AVISO_MUDANCA.read_text(encoding="utf-8"))

    def test_renomear_coluna_avisa_mesmo_sem_perder_dado(self):
        c.conferir_formato_da_fonte({"campos": {"data": "nome"}, "cabecalho": ["a"]})
        c.conferir_formato_da_fonte({"campos": {"data": "conteudo"}, "cabecalho": ["zzz"]})
        self.assertIn("renomeou", c.AVISO_MUDANCA.read_text(encoding="utf-8"))


class TestTetoDeTempo(unittest.TestCase):
    """O retry não pode virar uma pendura de horas quando o IMA está lento."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        hoje = datetime.date.today().isoformat()
        diario = pathlib.Path(self.tmp.name) / "diario.csv"
        diario.write_text(
            "data,ptvs,total_t,prata_t,nanica_t,outras_t,"
            "cfo_ptvs,cfo_total_t,cfo_prata_t,cfo_nanica_t,cfo_outras_t\n"
            f"{hoje},10,100.0,60.0,40.0,0.0,,,,,\n",
            encoding="utf-8",
        )
        # um registro por planilha: 0 registros agora é falha (guard do .xls mudo)
        um_registro = [(hoje, "JAÍBA", "BELO HORIZONTE", "PRATA ANÃ", 1.0, "cfo")]
        self.patches = [
            mock.patch.object(c, "CSV_DIARIO", diario),
            mock.patch.object(c, "CSV_MUNICIPIOS", pathlib.Path(self.tmp.name) / "mun.csv"),
            mock.patch.object(c, "ESTADO_FONTE", pathlib.Path(self.tmp.name) / "estado.json"),
            mock.patch.object(c, "AVISO_MUDANCA", pathlib.Path(self.tmp.name) / "aviso.txt"),
            mock.patch.object(c, "ILEGIVEIS", pathlib.Path(self.tmp.name) / "ilegiveis.json"),
            mock.patch.object(c, "AVISO_ILEGIVEIS", pathlib.Path(self.tmp.name) / "ilegiveis.txt"),
            mock.patch.object(c, "iterar_linhas_excel",
                              lambda conteudo, url, layout=None: iter(um_registro)),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_para_de_baixar_ao_estourar_o_teto(self):
        urls = [f"https://ima/f{n}.xlsx" for n in range(30)]
        # relógio falso: cada download "gasta" 60 s; o teto de 12 min corta na 12ª
        relogio = {"t": 0.0}

        def monotonic_falso():
            return relogio["t"]

        def get_falso(*_a, **_k):
            relogio["t"] += 60.0
            return _resposta_ok()

        with mock.patch.object(c, "listar_urls_planilhas", return_value=urls), \
             mock.patch.object(c, "get_com_retry", side_effect=get_falso) as get, \
             mock.patch.object(c.time, "monotonic", monotonic_falso):
            saida = c.coletar()

        self.assertEqual(saida, 0, "teto estourado degrada, não derruba a coleta")
        self.assertEqual(get.call_count, 13, "deve parar assim que passar de 12 min")
        self.assertLess(get.call_count, len(urls), "não pode baixar tudo depois do teto")

    def test_planilha_que_parseia_zero_registros_conta_como_FALHA(self):
        """O .xls de 11-13/05 entrou mudo com '0 registros' — nunca mais em silêncio."""
        hoje = datetime.date.today().isoformat()
        cheia = [(hoje, "JAÍBA", "RIO DE JANEIRO", "PRATA ANÃ", 1.0, "cfo")]

        def parse(conteudo, url, layout=None):
            return iter(cheia if url.endswith("boa.xlsx") else ())

        saida = io.StringIO()
        with mock.patch.object(c, "listar_urls_planilhas",
                               return_value=["https://ima/boa.xlsx", "https://ima/muda.xlsx"]), \
             mock.patch.object(c, "get_com_retry", return_value=_resposta_ok()), \
             mock.patch.object(c, "iterar_linhas_excel", parse), \
             contextlib.redirect_stdout(saida):
            resultado = c.coletar()

        texto = saida.getvalue()
        self.assertEqual(resultado, 0, "uma planilha muda não derruba a coleta inteira")
        self.assertIn("FALHA em https://ima/muda.xlsx", texto)
        self.assertIn("0 registros aproveitados", texto)
        self.assertNotIn("ok: /muda.xlsx", texto, "muda NUNCA pode ser reportada como ok")

    def test_sem_estouro_baixa_todas(self):
        urls = [f"https://ima/f{n}.xlsx" for n in range(5)]
        with mock.patch.object(c, "listar_urls_planilhas", return_value=urls), \
             mock.patch.object(c, "get_com_retry", return_value=_resposta_ok()) as get:
            saida = c.coletar()
        self.assertEqual(saida, 0)
        self.assertEqual(get.call_count, len(urls))


if __name__ == "__main__":
    unittest.main()
