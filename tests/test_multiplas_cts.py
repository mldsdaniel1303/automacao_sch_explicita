"""Regressões do vínculo entre grades CTS, captura SCH e prova CCT já existente."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'automacao_sch_explicita'))
from funcoes_sch import avaliar_linhas_cts_re


class MultiplasCTSTests(unittest.TestCase):
    def setUp(self):
        self.tabelas = [
            {'cabecalho': ['Frequência (MHz)', 'Potência de Saída (W)'], 'linhas': [['2400', '1']]},
            {'cabecalho': ['Frequência (MHz)', 'Intensidade de Campo', 'Distância'],
             'linhas': [['13,56', '2', '3']]},
        ]
        self.linhas = [
            {'campo': f'campo-{i}', 'grade': f'grade-{i}', 'tabela': t, 'cabecalhos': t['cabecalho'],
             'valor_atual': valor}
            for i, (t, valor) in enumerate(zip(self.tabelas, (' texto existente  ', '')), 1)
        ]
        self.comparacao = {'tabelas': [
            {'tabela_sch': i, 'partes_cct': [{'tabela_cct': i, 'comparacao': {
                'correspondencias_registros': [{'correspondencia_identificada': True}]}}]}
            for i in (1, 2)
        ]}
        self.documentos = [
            {'secao': 'secundarias', 'contexto': f'Funcionalidade Adicional {i}: {nome}',
             'paginas_origem': [i + 1]}
            for i, nome in enumerate(('Transceptor de Radiação Restrita',
                                      'Sistema de Identificação por Radiofrequência'), 1)
        ]

    def avaliar(self):
        return avaliar_linhas_cts_re(self.linhas, {'tabelas': self.tabelas}, self.comparacao,
                                     {'tabela_tecnica_cct': {'tabelas_identificadas': self.documentos}})

    def test_uma_cts_com_regra_e_texto_igual(self):
        self.linhas.pop()
        esperado = self.avaliar()[0]['titulo_esperado']
        self.linhas[0]['valor_atual'] = esperado
        r = self.avaliar()[0]
        self.assertEqual(r['comparacao_titulo'], 'coincidente')
        self.assertTrue(r['preservar_existente'])

    def test_duas_familias_e_preservacao_dos_valores(self):
        antes = deepcopy(self.linhas)
        a, b = self.avaliar()
        self.assertIn('Transceptor de Radiação Restrita', a['titulo_esperado'])
        self.assertIn('Sistema de Identificação por Radiofrequência', b['titulo_esperado'])
        self.assertEqual(a['valor_atual'], ' texto existente  ')
        self.assertEqual(a['comparacao_titulo'], 'divergente_preservado')
        self.assertTrue(a['preservar_existente'])
        self.assertEqual(b['comparacao_titulo'], 'vazio_sem_edicao')
        self.assertEqual(self.linhas, antes)

    def test_ordem_invertida_e_ids_dinamicos(self):
        self.linhas.reverse()
        self.linhas[0]['campo'] = 'outro-id'
        self.assertEqual([r['tabela_cct'] for r in self.avaliar()], [2, 1])

    def test_mesma_familia_distingue_por_linhas_e_recusa_copia_ambigua(self):
        self.tabelas[1]['cabecalho'] = self.tabelas[0]['cabecalho']
        self.tabelas[1]['linhas'] = [['5800', '2']]
        self.assertEqual([r['tabela_cct'] for r in self.avaliar()], [1, 2])
        self.tabelas[1]['linhas'] = self.tabelas[0]['linhas']
        self.assertTrue(all(r['status'] == 'inconclusivo' for r in self.avaliar()))

    def test_campo_ausente_ou_duplicado(self):
        self.linhas[0]['campo'] = None
        self.assertEqual(self.avaliar()[0]['status'], 'inconclusivo')
        self.linhas[0]['campo'] = self.linhas[1]['campo']
        self.assertTrue(all(r['titulo_esperado'] is None for r in self.avaliar()))

    def test_sem_titulo_documental_ou_sem_par_mantem_inconclusivo(self):
        self.documentos[0]['contexto'] = 'Potência de saída'
        self.comparacao['tabelas'][1]['partes_cct'][0]['comparacao']['correspondencias_registros'].clear()
        a, b = self.avaliar()
        self.assertIsNone(a['titulo_esperado'])
        self.assertEqual(a['valor_atual'], ' texto existente  ')
        self.assertIsNone(b['titulo_esperado'])
        self.assertNotIn('comparacao_titulo', a)
