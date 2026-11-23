import copy
from pathlib import Path
import sys
import unittest
import tempfile
import hashlib
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'automacao_sch_explicita'))
import fluxo_sch as f
import funcoes_sch as s
import gerador_relatorio as g
import pdf_parser as p
import mvp_simplificada_re as m
from selenium.common.exceptions import TimeoutException


class ExecucaoRETests(unittest.TestCase):
    def test_datas_integradas_preservam_eventos_e_origens(self):
        for inicial, revisao, sch, status in [('15/05/2026','10/06/2026','15/05/2026','ok'),
                ('18/05/2026','04/08/2026','18/05/2026','ok'),
                ('10/06/2026','01/09/2026','02/03/2027','divergente')]:
            dados={'data_certificacao':inicial,'data_emissao':revisao,'data_validade':'10/06/2028'}
            resumo={'modo_analise_re':'analise_simplificada'}
            with patch.object(f,'parsear_certificado_pdf',return_value=copy.deepcopy(dados)), patch.object(f,'avaliar_validade_cct',return_value={}):
                f._conferir_cct_sch_independente_re(None,None,{},'fake.pdf',
                    {'data_certificado':sch,'data_validade':'10/06/2028'},resumo,False)
            self.assertEqual(resumo['comparacao_datas_sch_cct']['status_geral'],status)
            self.assertEqual(resumo['dados_pdf']['data_emissao'],revisao)
            self.assertEqual(resumo['dados_pdf']['data_certificacao'],inicial)
            linhas=dict(g._linhas_tabela_cct(resumo))
            self.assertEqual(linhas['Data de emissão'],revisao)
            self.assertEqual(linhas['Data da certificação inicial'],inicial)

    def test_rotulo_bilingue_nao_aceita_endereco(self):
        for texto in ('Rod Br-999, Km 10, CEP: 00000-000', '381 Estrada, Km 10, Armz 2',
                      'No. B602, Building 1, Street 2'):
            self.assertTrue(p._parece_endereco_empresa(texto))
            self.assertEqual(p._empresa_em_rotulo_bilingue(['Nome e endereço do solicitante '+texto], 'solicitante'),'')
        self.assertFalse(p._parece_endereco_empresa('Empresa Sintetica LTDA'))

    def test_tipo_explicito_eta_prevalece_sobre_mencao_rr(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as pasta:
            arquivo=Path(pasta)/'sintetico.pdf'
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((30,30),'TIPO DE PRODUTO / Type of Product:\nEstacao terminal de acesso - ETA\nObservacao: radiacao restrita')
                pdf.save(arquivo)
            dados=p.parsear_certificado_pdf(arquivo)
        self.assertEqual(dados['tipo_produto'],'Estacao terminal de acesso - ETA')

    def test_sigla_documental_nao_cria_equivalencia_entre_eta_e_rr(self):
        req={'tipo_produto':'Estação Terminal de Acesso'}
        for nome,diverge in [('Estação terminal de acesso – ETA',False),('Transceptor de Radiação Restrita',True)]:
            r=s.comparar_dados_sch_x_cct(req,{'tipo_produto':nome,'tipo_produto_origem':'rotulo_explicito_cct'},modo_simplificado=True)
            self.assertEqual(next(c for c in r['comparacoes'] if c['campo']=='tipo_produto')['diverge'],diverge)

    def test_estado_pendente_bloqueia_nova_tentativa(self):
        req={'_salvamento_ct_pendente':{'estado_servidor_indeterminado':True}}
        with patch.object(m,'ler_observacao_atual_re') as ler:
            with self.assertRaises(m.SalvamentoCTIndeterminado):m.preencher_caracteristicas_conservadoras_re(None,None,req,[],{})
        ler.assert_not_called()

    def test_erro_na_releitura_preserva_tentativa_pendente_no_relatorio(self):
        req={'requerimento':'00123/99','tipo_produto':'Transceptor de Radiação Restrita',
             'modelo_sch_dados_gerais':'Modelo','_salvamento_ct_pendente':{'tentativa_iniciada':True}}
        resumo={'pdf_cct':'fake.pdf','dados_pdf':{'numero_certificado':'TEST'},
                'dados_certificado_sch':{'numero_certificado':'TEST'},
                'conferencia_sch_cct':{'status_geral':'parcial'}}
        with tempfile.TemporaryDirectory() as pasta:
            arquivo=Path(pasta)/'fake.pdf';arquivo.write_bytes(b'fixture sintetica')
            resumo['pdf_cct']=str(arquivo)
            resumo['confirmacao_cct_re']={'status':'confirmado','arquivo':str(arquivo),
                'sha256':hashlib.sha256(arquivo.read_bytes()).hexdigest()}
            from registro_escrita_opcao4 import RegistroEscrita
            registro = RegistroEscrita(req['requerimento'], Path(pasta)/'registro.sqlite3')
            with patch('registro_escrita_opcao4.RegistroEscrita', return_value=registro), \
                 patch.object(f,'extrair_dados_certificado_sch',return_value={'numero_certificado':'TEST','modelo_sch_dados_gerais':'Modelo'}), \
                 patch.object(f,'preencher_caracteristicas_conservadoras_re',side_effect=TimeoutException('releitura')):
                r=f._preencher_abas_com_regras_em_analise_no_re(Mock(),Mock(),req,resumo)
        self.assertTrue(r['caracteristicas_tecnicas']['estado_servidor_indeterminado'])
        self.assertFalse(r['caracteristicas_tecnicas']['repetir_automaticamente'])

    def test_relatorio_preserva_indeterminacao(self):
        texto=g._html_preenchimento_simplificado_re({'modo_analise_re':'analise_simplificada',
            'preenchimento_analise_simplificada_re':{'caracteristicas_tecnicas':{'estado_servidor_indeterminado':True}}})
        self.assertIn('INDETERMINADO',texto)


if __name__=='__main__':unittest.main()
