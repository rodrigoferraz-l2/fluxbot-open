"""Bloqueia alterações em repasses comunicados antes de escrever a competência."""
import hashlib
import json
import os
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

CAMPOS = (
    "crm", "competencia", "mes_referencia", "vlr_produtividade", "vlr_cirurgia",
    "vlr_consulta", "vlr_bruto", "vlr_imposto", "vlr_rateio", "vlr_glosa",
    "vlr_liquido", "num_procedimentos", "variacao_pct",
)
PROTEGIDOS = CAMPOS[2:-1]


class RevisaoNecessaria(RuntimeError):
    def __init__(self, caminho):
        self.caminho = str(caminho)
        super().__init__("Importação bloqueada: repasse já comunicado mudou. Revisão: " + self.caminho)


def _valor(campo, valor):
    if campo.startswith("vlr_"):
        if valor is None:
            return None
        numero = Decimal(str(valor))
        if not numero.is_finite():
            raise ValueError("Valor financeiro não finito")
        return str(numero.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return valor


def validar_comunicados(conn, competencia, candidatos, pasta):
    """Candidatos são o lote completo da competência; não altera o banco.

    Relatório determinístico fora do banco preserva proposta e versão vigente mesmo
    se o chamador fizer rollback. Nunca libera a revisão automaticamente.
    """
    propostos = {str(item[0]): dict(zip(CAMPOS, item)) for item in candidatos}
    cursor = conn.execute(
        "SELECT * FROM repasses WHERE competencia = ? AND mensagem_enviada = 1",
        (competencia,),
    )
    colunas = [col[0] for col in cursor.description]
    revisoes = []
    for registro in cursor.fetchall():
        anterior = dict(zip(colunas, registro))
        novo = propostos.get(str(anterior["crm"]))
        alterados = list(PROTEGIDOS) if novo is None else [
            campo for campo in PROTEGIDOS
            if _valor(campo, anterior[campo]) != _valor(campo, novo[campo])
        ]
        if alterados:
            revisoes.append({
                "crm": anterior["crm"], "competencia": competencia,
                "motivo": "ausente_na_fonte" if novo is None else "valor_alterado",
                "campos": alterados,
                "anterior": {k: anterior[k] for k in CAMPOS},
                "proposto": novo,
            })
    if not revisoes:
        return

    fontes = {}
    for arquivo in sorted(Path(pasta).glob("*.xlsx")):
        digest = hashlib.sha256()
        with arquivo.open("rb") as stream:
            for bloco in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(bloco)
        fontes[arquivo.name] = digest.hexdigest()
    relatorio = {"versao": 1, "competencia": competencia, "fontes_sha256": fontes,
                 "revisoes": sorted(revisoes, key=lambda r: str(r["crm"]))}
    conteudo = json.dumps(relatorio, ensure_ascii=False, sort_keys=True, indent=2)
    digest = hashlib.sha256(conteudo.encode()).hexdigest()
    banco = conn.execute("PRAGMA database_list").fetchone()[2]
    diretorio = (Path(banco).parent if banco else Path(pasta)) / "revisoes_repasses"
    diretorio.mkdir(mode=0o700, parents=True, exist_ok=True)
    destino = diretorio / (competencia + "-" + digest + ".json")
    try:
        fd = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w") as stream:
            stream.write(conteudo)
    raise RevisaoNecessaria(destino)
