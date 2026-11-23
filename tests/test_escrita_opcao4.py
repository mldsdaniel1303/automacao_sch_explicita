"""Validação offline dos pontos de escrita da opção 4."""
from contextlib import ExitStack
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from selenium.common.exceptions import TimeoutException

MODULOS = Path(__file__).resolve().parents[1] / 'automacao_sch_explicita'
sys.path.insert(0, str(MODULOS))
import fluxo_sch as fluxo
import funcoes_sch as sch
import mvp_simplificada_re as mvp
from registro_escrita_opcao4 import EscritaIndeterminada, RegistroEscrita


class SalvamentoCTTests(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.db = Path(pasta.name) / 'registro.sqlite3'
        self.registro = RegistroEscrita('00001/99', self.db)
        self.driver, self.wait, self.botao, self.campo, self.novo = [Mock() for _ in range(5)]
        self.texto = 'Texto sintético.  Com espaços!'
        for campo in (self.campo, self.novo):
            campo.get_dom_attribute.return_value = 'form:obs'
            campo.get_property.return_value = self.texto
        contexto = self.enterContext(ExitStack())
        for funcao in ('clicar_aba_dados_gerais', 'clicar_aba_caracteristicas_tecnicas',
                       'entrar_iframe_detalhe_analise', '_clicar_com_fallback'):
            contexto.enter_context(patch.object(sch, funcao))
        self.alerta = contexto.enter_context(patch.object(sch, 'WebDriverWait'))
        self.alerta.return_value.until.side_effect = TimeoutException('sem alerta')
        contexto.enter_context(patch('controles_acompanhar.aguardar_ajax'))
        self.controles = contexto.enter_context(patch.object(sch, 'localizar_controles_caracteristicas_tecnicas'))
        self.antes = {'campo': self.campo, 'botao': self.botao}
        self.depois = {'campo': self.novo}
        self.controles.side_effect = [self.antes, self.depois]

    def salvar(self, **kwargs):
        return sch.salvar_caracteristicas_tecnicas(
            self.driver, self.wait, self.texto, confirmacao_conservadora=True,
            registro=self.registro, **kwargs)

    def registros(self):
        from contextlib import closing
        with closing(sqlite3.connect(self.db)) as conexao:
            return conexao.execute(
                'SELECT operacao, campos, resultado, iniciada_em, confirmada_em FROM tentativas'
            ).fetchall()

    def test_reserva_antes_do_unico_clique_e_confirma_depois_da_reabertura(self):
        def verificar_reserva():
            self.assertEqual(self.registros()[0][2], 'INDETERMINADO')
        self.botao.click.side_effect = verificar_reserva
        r = self.salvar()
        self.assertTrue(r['observacao_confirmada'])
        self.assertEqual(self.registros()[0][2], 'CONFIRMADO')
        self.assertTrue(all(self.registros()[0][3:]))
        self.botao.click.assert_called_once()
        sch._clicar_com_fallback.assert_not_called()
        sch.clicar_aba_dados_gerais.assert_called_once()
        sch.clicar_aba_caracteristicas_tecnicas.assert_called_once()

    def test_releitura_exige_igualdade_integral(self):
        for i, texto in enumerate((self.texto.replace('  ', ' '),
                                   self.texto.replace('é', 'e'), self.texto.rstrip('!'))):
            with self.subTest(texto=texto):
                self.registro = RegistroEscrita(f'{i+1:05d}/99', self.db)
                self.controles.side_effect = [self.antes, self.depois]
                self.novo.get_property.return_value = texto
                self.botao.reset_mock()
                r = self.salvar()
                self.assertTrue(r['estado_servidor_indeterminado'])
                self.assertEqual(self.registros()[-1][2], 'INDETERMINADO')
                self.botao.click.assert_called_once()

    def test_timeout_bloqueia_reexecucao_e_novo_processo(self):
        self.botao.click.side_effect = TimeoutException('resposta perdida depois do envio')
        self.assertTrue(self.salvar()['estado_servidor_indeterminado'])
        ler = Mock()
        with patch.object(mvp, 'ler_observacao_atual_re', ler):
            for registro in (self.registro, RegistroEscrita('00001/99', self.db)):
                with self.assertRaises(EscritaIndeterminada):
                    mvp.preencher_caracteristicas_conservadoras_re(
                        self.driver, self.wait, {}, [], {}, registro=registro)
        ler.assert_not_called()
        codigo = (
            'import sys; from registro_escrita_opcao4 import RegistroEscrita, EscritaIndeterminada\n'
            'try: RegistroEscrita("00001/99", sys.argv[1]).iniciar("Outra operação", ("Campo",))\n'
            'except EscritaIndeterminada: sys.exit(23)\n'
        )
        processo = subprocess.run([sys.executable, '-c', codigo, str(self.db)], cwd=MODULOS,
                                  capture_output=True, timeout=15)
        self.assertEqual(processo.returncode, 23, processo.stderr.decode(errors='replace'))
        self.assertEqual(len(self.registros()), 1)
        self.botao.click.assert_called_once()
        sch._clicar_com_fallback.assert_not_called()

    def test_cts_exclusivo_preserva_observacao_e_registra_apenas_cts(self):
        self.antes['titulo'], self.depois['titulo'] = Mock(), Mock()
        for cts in (self.antes['titulo'], self.depois['titulo']):
            cts.get_property.return_value = 'Título sintético'
            cts.get_dom_attribute.return_value = 'form:cts'
        r = self.salvar(titulo_secundario_esperado='Título sintético', campos=('CTS',))
        self.assertTrue(r['titulo_secundario_confirmado'])
        self.assertFalse(r['observacao_confirmada'])
        self.assertEqual(self.registros()[0][1], '["CTS"]')

    def test_sem_botao_da_secao_nao_ha_tentativa(self):
        self.antes['botao'] = None
        r = self.salvar()
        self.assertEqual(r['motivo'], 'botao_salvar_nao_encontrado')
        self.botao.click.assert_not_called()
        self.assertFalse(self.db.exists())

    def test_identidade_muda_entre_validacao_e_clique(self):
        contexto = Mock(side_effect=[None, RuntimeError('Outro requerimento')])
        with self.assertRaisesRegex(RuntimeError, 'Outro requerimento'):
            self.salvar(contexto=contexto)
        self.botao.click.assert_not_called()
        self.assertFalse(self.db.exists())

    def test_edicao_recusa_controle_diferente_da_leitura(self):
        self.controles.side_effect = [{'campo': self.novo, 'botao': self.botao}]
        with self.assertRaisesRegex(RuntimeError, 'Observação'):
            sch.preencher_observacao_caracteristicas(
                self.driver, self.wait, self.texto, controle_validado=self.campo)
        self.campo.send_keys.assert_not_called()
        self.novo.send_keys.assert_not_called()

    def test_leitura_anterior_a_outra_gravacao_confirmada_exige_revisao(self):
        outro = RegistroEscrita('00001/99', self.db)
        self.registro.verificar()
        outro.confirmar(outro.iniciar('Acompanhar Processo', ('Checkbox',)))
        with self.assertRaisesRegex(RuntimeError, 'outra tentativa'):
            self.salvar()
        self.botao.click.assert_not_called()
        self.assertEqual(len(self.registros()), 1)


class MinutaSARTests(unittest.TestCase):
    def test_timeout_e_releitura_integral_na_minuta(self):
        texto = 'Preexistente.  \nEnsaio de SAR não aplicável.'
        for estado in ('confirmado', 'divergente', 'timeout'):
            with self.subTest(estado=estado), tempfile.TemporaryDirectory() as pasta, ExitStack() as st:
                registro = RegistroEscrita('00001/99', Path(pasta) / 'registro.sqlite3')
                driver, wait, campo, relido, botao, contexto = [Mock() for _ in range(6)]
                campo.get_property.return_value = texto
                relido.get_property.return_value = texto if estado == 'confirmado' else texto.strip() + ' '
                campo.get_dom_attribute.return_value = relido.get_dom_attribute.return_value = 'form:especificacoes'
                st.enter_context(patch.object(sch, '_campo_sar_opcao4', side_effect=[campo, relido]))
                st.enter_context(patch.object(sch, '_localizar_botao_salvar_minuta', return_value=botao))
                st.enter_context(patch.object(sch, '_mensagens_erro_corrigir_minuta', return_value=[]))
                st.enter_context(patch.object(sch, '_confirmar_dialogo_salvar_minuta'))
                st.enter_context(patch('controles_acompanhar.aguardar_ajax'))
                for nome in ('voltar_da_tela_corrigir_minuta', 'clicar_corrigir_minuta',
                             'abrir_secao_especificacao_minuta'):
                    st.enter_context(patch.object(sch, nome, return_value=True))
                if estado == 'timeout':
                    botao.click.side_effect = TimeoutException('resposta perdida')
                if estado == 'confirmado':
                    self.assertTrue(sch._salvar_sar_opcao4(driver, wait, campo, texto, contexto, registro)['salvo'])
                    registro.verificar()
                    sch.clicar_corrigir_minuta.assert_called_once()
                else:
                    with self.assertRaises(EscritaIndeterminada):
                        sch._salvar_sar_opcao4(driver, wait, campo, texto, contexto, registro)
                    with self.assertRaises(EscritaIndeterminada):
                        registro.verificar()
                botao.click.assert_called_once()


class IdentidadeTests(unittest.TestCase):
    def test_numero_rotulado_e_identificadores_do_iframe(self):
        driver = Mock()
        base = {'caminho': '/mosaico/sch/detalhe', 'idRequerimento': '7',
                'codCct': ['8'], 'codInstancia': ['9']}
        url = 'https://sistemasnet.anatel.gov.br/mosaico/sch/detalhe?idRequerimento=7&codCct=8&codInstancia=9'
        for atual, endereco, numero, ok in (
            (base, url, '00001/99', True),
            (base, url, '00002/99', False),
            (dict(base, codInstancia=['10']), url + '0', '00001/99', False),
            (base, url.replace('idRequerimento=7', 'idRequerimento=6'), '00001/99', False),
        ):
            with self.subTest(atual=atual, endereco=endereco, numero=numero):
                driver.execute_script.side_effect = [
                    endereco, {'frame': 'iframe', 'evidencias': [{'valores': [numero]}]}]
                with patch('diagnostico_estrutura_sch.contexto_iframe', return_value=atual):
                    if ok:
                        self.assertEqual(fluxo._confirmar_vinculo_escrita_opcao4(
                            driver, '00001/99', base), base)
                    else:
                        with self.assertRaises(RuntimeError):
                            fluxo._confirmar_vinculo_escrita_opcao4(driver, '00001/99', base)

    def test_mudanca_de_identidade_na_aba_impede_edicao_do_campo(self):
        contexto = Mock(side_effect=RuntimeError('Outro requerimento'))
        with patch.object(mvp, 'ler_observacao_atual_re', return_value={'localizado': True, 'texto': ''}), \
             patch.object(sch, 'preencher_observacao_caracteristicas') as preencher:
            with self.assertRaisesRegex(RuntimeError, 'Outro requerimento'):
                mvp.preencher_caracteristicas_conservadoras_re(
                    Mock(), Mock(), {}, [], {'observacao_texto': 'Sintético'}, contexto=contexto)
        preencher.assert_not_called()


class DOMTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('SCH_TEST_CHROME'), 'Chrome local via SCH_TEST_CHROME')
    def test_vinculos_jsf_e_secoes_distintas(self):
        import inspect
        from controles_acompanhar import ler_campos_inferiores

        # Extrai a expressão literal usada pelo diagnóstico, sem acessar o SCH.
        import ast
        comando = ast.parse(inspect.getsource(ler_campos_inferiores)).body[0].body[0].value
        inferiores = ast.literal_eval(comando.args[0])
        with tempfile.TemporaryDirectory() as pasta:
            pagina = Path(pasta) / 'jsf.html'
            pagina.write_text('''<meta charset="utf-8">
<form id="formAnalise">
<button type="button" class="botao-ativo">Características Técnicas</button>
<div class="ui-panel-content"><span class="panelGridNoBorder" id="tecnica">
<table><tr><td>
<table class="ui-panelgrid" id="grade0"><tr><td><label>Título/Descrição para Características Técnicas Secundárias:</label></td><td><textarea id="cts0"></textarea></td></tr></table><br>
<table class="primefacesDataTable"><tr><th>Faixa de Frequências Tx</th><th>Potência Máxima de Saída</th></tr></table>
<table class="ui-panelgrid" id="grade1"><tr><td><label>Título/Descrição para Características Técnicas Secundárias:</label></td><td><textarea id="cts1"></textarea></td></tr></table><br>
<table class="primefacesDataTable"><tr><th>Faixa de Frequências</th><th>Intensidade de Campo</th></tr></table>
<table class="ui-panelgrid"><tr id="linhaObs"><td><label id="rotuloObs">Observação:</label></td><td><textarea id="obs"></textarea></td></tr></table>
</td></tr></table><div id="rodape"><button type="button" id="salvarCT">Salvar</button></div>
</span></div>
<div id="retornoParaEstudoDiv"><table class="ui-panelgrid"><tr id="linhaJust"><td><label for="formAnalise:componente:justificativa">Justificativa:</label></td>
<td><textarea id="formAnalise:componente:justificativa:input"></textarea></td></tr></table></div>
<div id="formAnalise:acompanharProcessoPanel"><textarea id="acomp"></textarea></div>
<textarea id="formAnalise:descricao"></textarea><button type="button" id="salvarOutro">Salvar</button>
</form><output></output><script>
const ct = () => {''' + sch._SCRIPT_CONTROLES_CT + '''};
const inferiores = () => {''' + inferiores + '''};
const r = [];
const obs = document.getElementById('obs'), rotulo = document.getElementById('rotuloObs');
const just = document.getElementById('formAnalise:componente:justificativa:input');
const botao = document.getElementById('salvarCT');
let c = ct();
r.push(c?.campo.id === 'obs' && c.botao.id === 'salvarCT' && c.titulo === null);
r.push(c?.linhas_cts.map(l => [l.campo.id,l.contexto]).flat().join(',') === 'cts0,frequencia_potencia,cts1,intensidade');
r.push(inferiores().justificativa === just.id);
for (const outro of ['formAnalise:descricao', 'formAnalise:componente:justificativa:input', 'acomp']) {
    rotulo.setAttribute('for',outro);
    r.push(ct() === null);
}
rotulo.removeAttribute('for');
obs.hidden = true; r.push(ct() === null); obs.hidden = false;
obs.remove(); r.push(ct() === null); document.querySelector('#linhaObs td:last-child').append(obs);
const extra = obs.cloneNode(); extra.id = 'extra'; extra.hidden = true; obs.after(extra);
r.push(ct() === null); extra.remove();
botao.closest('div').remove(); r.push(ct()?.botao === null);
const campoCTS = document.getElementById('cts1'); campoCTS.hidden = true;
r.push(ct()?.linhas_cts[1].campo === null && ct()?.titulo === null);
just.hidden = true; r.push(inferiores().justificativa === null); just.hidden = false;
const duplicado = just.cloneNode(); just.after(duplicado);
r.push(inferiores().justificativa === null); duplicado.remove();
const label = document.querySelector('#linhaJust label'); label.setAttribute('for','acomp');
r.push(inferiores().justificativa === null);
document.querySelector('output').textContent = r.every(Boolean) + ':' + r.length;
</script>''', encoding='utf-8')
            r = subprocess.run(
                [os.environ['SCH_TEST_CHROME'], '--headless=new', '--disable-gpu',
                 '--disable-background-networking', '--no-first-run',
                 f'--user-data-dir={Path(pasta) / "perfil"}', '--dump-dom', pagina.as_uri()],
                capture_output=True, timeout=30, check=True,
            )
            self.assertIn(b'<output>true:14</output>', r.stdout)

    @unittest.skipUnless(os.environ.get('SCH_TEST_CHROME'), 'Chrome local via SCH_TEST_CHROME')
    def test_observacao_e_salvar_exigem_vinculo_no_dom(self):
        with tempfile.TemporaryDirectory() as pasta:
            pagina = Path(pasta) / 'sintetica.html'
            pagina.write_text('''<meta charset="utf-8">
<form><label for="outra">Descrição</label><textarea id="outra"></textarea>
<button id="errado" type="button">Salvar</button></form>
<form><fieldset><legend>Características Técnicas</legend>
<label for="obs">Observação:</label><textarea id="obs"></textarea>
<button id="certo" type="button">Salvar</button></fieldset>
<button id="fora" type="button">Salvar</button></form>
<output></output><script>const localizar = () => {''' + sch._SCRIPT_CONTROLES_CT + '''};
const resultados = [];
let atual = localizar();
resultados.push(atual?.campo.id, atual?.botao.id);
document.querySelector('#certo').remove();
resultados.push(localizar()?.botao === null);
document.querySelector('fieldset').insertAdjacentHTML('beforeend',
    '<label for="outraObs">Observação</label><textarea id="outraObs"></textarea>');
resultados.push(localizar() === null);
document.querySelector('label[for="outraObs"]').remove();
document.querySelector('#outraObs').id = 'obs';
resultados.push(localizar() === null);
document.querySelector('output').textContent = JSON.stringify(resultados);
</script>''', encoding='utf-8')
            r = subprocess.run(
                [os.environ['SCH_TEST_CHROME'], '--headless=new', '--disable-gpu',
                 '--disable-background-networking', '--no-first-run',
                 f'--user-data-dir={Path(pasta) / "perfil"}', '--dump-dom', pagina.as_uri()],
                capture_output=True, timeout=30, check=True,
            )
            self.assertIn(b'<output>["obs","certo",true,true,true]</output>', r.stdout)
