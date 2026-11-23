"""Registro local de salvamentos da opção 4."""
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3


class EscritaIndeterminada(RuntimeError):
    def __init__(self, operacao=None, campos=(), tentativa=None):
        super().__init__('Há salvamento INDETERMINADO para este requerimento. Revisão humana necessária.')
        self.resultado_salvamento = {'estado_servidor_indeterminado': True,
                                     'operacao': operacao, 'campos': campos, 'tentativa': tentativa}


class RegistroEscrita:
    def __init__(self, requerimento, caminho=None):
        if not requerimento:
            raise ValueError('Requerimento obrigatório para registrar escrita.')
        self.requerimento = requerimento
        self.caminho = Path(caminho) if caminho is not None else (
            Path.home() / '.automacao_sch' / 'dados_locais' / 'escritas_opcao4.sqlite3'
        )
        self._ultima_tentativa_lida = None

    @contextmanager
    def _abrir(self):
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        conexao = sqlite3.connect(self.caminho)
        try:
            with conexao:
                conexao.execute('''CREATE TABLE IF NOT EXISTS tentativas (
                    id INTEGER PRIMARY KEY, requerimento TEXT NOT NULL, operacao TEXT NOT NULL,
                    campos TEXT NOT NULL, iniciada_em TEXT NOT NULL,
                    resultado TEXT NOT NULL, confirmada_em TEXT
                )''')
                yield conexao
        finally:
            conexao.close()

    def _verificar(self, conexao):
        pendente = conexao.execute(
            "SELECT id, operacao, campos FROM tentativas WHERE requerimento=? AND resultado='INDETERMINADO'",
            (self.requerimento,),
        ).fetchone()
        if pendente:
            tentativa, operacao, campos = pendente
            raise EscritaIndeterminada(operacao, tuple(json.loads(campos)), tentativa)

    def verificar(self):
        with self._abrir() as conexao:
            conexao.execute('BEGIN')
            self._verificar(conexao)
            self._ultima_tentativa_lida = self._ultima_tentativa(conexao)

    def _ultima_tentativa(self, conexao):
        return conexao.execute(
            'SELECT COALESCE(MAX(id), 0) FROM tentativas WHERE requerimento=?',
            (self.requerimento,),
        ).fetchone()[0]

    def iniciar(self, operacao, campos):
        with self._abrir() as conexao:
            conexao.execute('BEGIN IMMEDIATE')
            self._verificar(conexao)
            if (self._ultima_tentativa_lida is not None
                    and self._ultima_tentativa(conexao) != self._ultima_tentativa_lida):
                raise RuntimeError('Houve outra tentativa desde a leitura dos campos. Revisão necessária.')
            return conexao.execute(
                '''INSERT INTO tentativas (requerimento, operacao, campos, iniciada_em, resultado)
                   VALUES (?, ?, ?, ?, 'INDETERMINADO')''',
                (self.requerimento, operacao, json.dumps(campos, ensure_ascii=False),
                 datetime.now().astimezone().isoformat()),
            ).lastrowid

    def confirmar(self, tentativa):
        with self._abrir() as conexao:
            alterada = conexao.execute(
                '''UPDATE tentativas SET resultado='CONFIRMADO', confirmada_em=?
                   WHERE id=? AND requerimento=? AND resultado='INDETERMINADO' ''',
                (datetime.now().astimezone().isoformat(), tentativa, self.requerimento),
            ).rowcount
            if alterada != 1:
                raise EscritaIndeterminada()
