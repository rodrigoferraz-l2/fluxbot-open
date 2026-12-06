"""
Wrappers de orquestracao: extracao de PDFs (via Docker), append SharePoint, atualizar DB.

Sao chamados pelo bot/admin_routes.py. Mantem os scripts originais
(pipeline-tope/extractor/src/*.py e db/atualizar_db_sharepoint.py) intocados.
"""
import os
import re
import sys
import shutil
import logging
import tempfile
import subprocess
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

# Diretorios usados na VPS:
DOCKER_IMAGE = "pipeline-tope-extractor:latest"
JOBS_BASE = "/tmp/fluxbot-extracao"

# A6 — defesa em profundidade: job_id virá tipicamente já validado pelo
# endpoint /admin/upload-pdfs (A5), mas /admin/extrair e /admin/sharepoint/append
# recebem job_id em models pydantic sem validacao. Aqui rejeitamos chars exoticos
# antes de criar o dir (path traversal) ou usa-lo em mount Docker (-v {job_dir}:/data).
_JOB_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class JobIdInvalido(ValueError):
    """job_id contem caracteres que poderiam permitir path traversal ou injecao."""

# Mapa tipo -> script + sheet/file name no SharePoint master (alinhado com pipeline-tope/append_sharepoint.py)
EXTRATORES = {
    "glosa": "extrair_glosa.py",
    "produtividade": "extrair_produtividade.py",
    "honorarios_consulta": "extrair_honorarios_consulta.py",
    "honorarios_cirurgia": "extrair_honorarios_cirurgia.py",
}


def garantir_job_dir(job_id: str) -> str:
    """Cria (se necessario) e retorna o diretorio do job.

    Levanta JobIdInvalido se o job_id contem chars fora de [a-zA-Z0-9_-]
    ou tem mais de 64 chars. Defesa em profundidade contra path traversal
    e injecao no mount Docker (A6).
    """
    if not isinstance(job_id, str) or not _JOB_ID_RE.match(job_id):
        raise JobIdInvalido(f"job_id invalido: {job_id!r}")
    job_dir = os.path.join(JOBS_BASE, f"job-{job_id}")
    os.makedirs(job_dir, exist_ok=True)
    return job_dir


def salvar_upload(job_dir: str, tipo: str, filename: str, conteudo: bytes) -> str:
    """Salva um arquivo do upload (PDF ou XLSX). Retorna o caminho local.

    Glosa normalmente vem como XLSX direto (sem precisar extracao). Os outros 3
    vem como PDF. Aqui aceitamos qualquer extensao suportada por tipo.
    """
    safe_ext = os.path.splitext(filename)[1].lower() or ".pdf"
    if safe_ext not in (".pdf", ".zip", ".xlsx", ".xls"):
        raise ValueError(f"extensao nao suportada: {safe_ext}")
    destino = os.path.join(job_dir, f"{tipo}{safe_ext}")
    with open(destino, "wb") as f:
        f.write(conteudo)
    return destino


def listar_pdfs(job_dir: str) -> dict:
    """Retorna mapa tipo -> caminho_arquivo dos arquivos presentes no job_dir.

    Aceita .pdf e .xlsx. Se ambos existem pra mesmo tipo, prefere xlsx
    (significa que ja foi processado/recebido direto).
    """
    encontrados = {}
    for tipo in EXTRATORES.keys():
        # tenta xlsx primeiro (preferencia)
        candidato_xlsx = os.path.join(job_dir, f"{tipo}.xlsx")
        candidato_pdf = os.path.join(job_dir, f"{tipo}.pdf")
        if os.path.isfile(candidato_xlsx):
            encontrados[tipo] = candidato_xlsx
        elif os.path.isfile(candidato_pdf):
            encontrados[tipo] = candidato_pdf
    return encontrados


def extrair_um_tipo(
    tipo: str,
    pdf_path: str,
    competencia_yyyy_mm: str,
    job_dir: str,
    timeout: int = 300,  # bump: a visão do convênio adiciona ~30-60s de chamadas à API
) -> dict:
    """Processa o arquivo do tipo. Retorna dict com resultado.

    Se input for XLSX: pula extracao, copia direto pra output dir.
    Se for PDF: roda Docker pipeline-tope-extractor (main.py).
    """
    if tipo not in EXTRATORES:
        raise ValueError(f"tipo invalido: {tipo}")
    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(pdf_path)

    # diretorios de saida e log dentro do job_dir
    out_dir_local = os.path.join(job_dir, "output")
    log_dir_local = os.path.join(job_dir, "logs")
    os.makedirs(out_dir_local, exist_ok=True)
    os.makedirs(log_dir_local, exist_ok=True)

    # ── CASO XLSX: pula extracao, copia direto ─────────────────────
    if pdf_path.lower().endswith((".xlsx", ".xls")):
        out_xlsx_local = os.path.join(out_dir_local, f"{tipo}_{competencia_yyyy_mm}_v1.xlsx")
        shutil.copy2(pdf_path, out_xlsx_local)
        log.info(f"{tipo}: XLSX recebido direto, copia para {out_xlsx_local}")
        linhas = _contar_linhas_xlsx(out_xlsx_local)
        resumo = resumo_por_medico(out_xlsx_local, tipo)
        qualidade = verificar_qualidade(out_xlsx_local, tipo)
        return {
            "tipo": tipo,
            "success": True,
            "out_xlsx": out_xlsx_local,
            "linhas": linhas,
            "resumo": resumo,
            "qualidade": qualidade,
            "stdout": "(arquivo XLSX recebido direto, sem extracao via Docker)",
            "stderr": "",
            "returncode": 0,
            "fonte": "xlsx_direto",
        }

    cmd = [
        "docker", "run", "--rm",
        "-v", f"{job_dir}:/data",
        "-e", "ANTHROPIC_API_KEY",  # visão do convênio; passa a key do host SEM valor no log
        DOCKER_IMAGE,
        # ENTRYPOINT do container ja eh 'python src/main.py'
        "--cliente", "tope",
        "--competencia", competencia_yyyy_mm,
        "--tipo", tipo,
        "--input", f"/data/{os.path.basename(pdf_path)}",
        "--output", "/data/output",
        "--log-dir", "/data/logs",
    ]
    log.info(f"running: {' '.join(cmd)}")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {
            "tipo": tipo,
            "success": False,
            "out_xlsx": None,
            "linhas": 0,
            "stdout": "",
            "stderr": f"TIMEOUT apos {timeout}s",
        }

    # main.py gera arquivo versionado: {tipo}_{competencia}_vN.xlsx
    # pega o mais recente (maior v)
    out_xlsx_local = _localizar_xlsx_gerado(out_dir_local, tipo, competencia_yyyy_mm)
    sucesso = proc.returncode == 0 and out_xlsx_local is not None
    linhas = _contar_linhas_xlsx(out_xlsx_local) if sucesso else 0
    resumo = resumo_por_medico(out_xlsx_local, tipo) if sucesso else {
        "total_valor": 0.0, "total_linhas": 0, "por_medico": []
    }
    qualidade = verificar_qualidade(out_xlsx_local, tipo) if sucesso else {"alertas": []}

    return {
        "tipo": tipo,
        "success": sucesso,
        "out_xlsx": out_xlsx_local,
        "linhas": linhas,
        "resumo": resumo,
        "qualidade": qualidade,
        "stdout": (proc.stdout or "")[-2000:],
        "stderr": (proc.stderr or "")[-2000:],
        "returncode": proc.returncode,
    }


def _localizar_xlsx_gerado(out_dir: str, tipo: str, competencia: str) -> Optional[str]:
    """Acha o XLSX versionado mais recente: {tipo}_{competencia}_vN.xlsx."""
    if not os.path.isdir(out_dir):
        return None
    import re
    pattern = re.compile(rf"^{re.escape(tipo)}_{re.escape(competencia)}_v(\d+)\.xlsx$")
    melhor_v = -1
    melhor_path = None
    for fname in os.listdir(out_dir):
        m = pattern.match(fname)
        if m:
            v = int(m.group(1))
            if v > melhor_v:
                melhor_v = v
                melhor_path = os.path.join(out_dir, fname)
    return melhor_path


def _contar_linhas_xlsx(path: str) -> int:
    """Conta linhas no XLSX (ignora header). Falha silenciosa -> 0."""
    try:
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True)
        ws = wb.active
        # max_row inclui header
        n = (ws.max_row or 1) - 1
        wb.close()
        return max(0, n)
    except Exception as e:
        log.warning(f"falha ao contar linhas em {path}: {e}")
        return 0


# Mapa tipo -> (sheet_name, coluna_medico, coluna_valor)
# Usado pra agregar resumo por medico em cada XLSX gerado
SCHEMA_RESUMO = {
    "glosa":               ("GlosaMédico",         "Médico",             "Desconto"),
    "honorarios_consulta": ("db geral consulta",   "nome_medico_header", "Vlr.Repasse"),
    "honorarios_cirurgia": ("db geral cirurgia",   "nome_medico_header", "Vlr.Repasse"),
    # produtividade: extractor RENOMEIA medico_executante -> 'Nome Médico' e Vlr.Repasse -> 'Valor Repasse'
    "produtividade":       (None,                  "Nome Médico",        "Valor Repasse"),
}


# Schema alternativo: XLSX nativo da clínica (sheet 'BASE CLINICA ...', headers na linha 5)
# Usado quando glosa eh subida direto sem passar pelo extractor PDF->XLSX
SCHEMA_CLINIC_NATIVO = {
    "skiprows": 4,  # headers na linha 5 (skip 4 linhas)
    "medico": "Prestador Atend.",
    "crm": "CÓD. Prestador Atend.",
    "valor": "VL_REPASSE",
    "paciente": "Paciente",
    "convenio": "Convênio",
    "procedimento": "Procedimento",
}


def _ler_df_xlsx(xlsx_path: str, sheet_name) -> Optional["pd.DataFrame"]:
    """Le XLSX tentando schema padrao primeiro, fallback pra schema nativo da clínica
    (sheet 'BASE CLINICA...', headers na linha 5). Retorna (df, eh_clinic_nativo).
    """
    import pandas as pd
    try:
        df = pd.read_excel(xlsx_path, sheet_name=sheet_name or 0, engine="openpyxl")
        # heuristica: muitas colunas "Unnamed" indicam header vazio na linha 1
        # (formato nativo da clínica tem headers na linha 5). Exige DF "largo" pra evitar
        # false positive em XLSX de teste pequenos.
        cols_unnamed = sum(1 for c in df.columns if str(c).startswith("Unnamed"))
        if len(df.columns) >= 6 and cols_unnamed >= len(df.columns) - 2:
            # provavelmente formato nativo da clínica — retenta com skiprows
            df = pd.read_excel(
                xlsx_path, sheet_name=0,
                skiprows=SCHEMA_CLINIC_NATIVO["skiprows"], engine="openpyxl",
            )
            return df, True
        return df, False
    except (ValueError, KeyError) as e:
        # sheet nao encontrada — pode ser formato nativo da clínica com sheet name diferente
        if "not found" in str(e).lower() or "Worksheet" in str(e):
            try:
                df = pd.read_excel(
                    xlsx_path, sheet_name=0,
                    skiprows=SCHEMA_CLINIC_NATIVO["skiprows"], engine="openpyxl",
                )
                return df, True
            except Exception:
                return None, False
        return None, False


def resumo_por_medico(xlsx_path: str, tipo: str) -> dict:
    """Le o XLSX gerado e agrega total + por medico.

    Retorna:
      {
        'total_valor': float,
        'total_linhas': int,
        'por_medico': [
          {'medico': nome, 'linhas': n, 'valor': total},
          ...  (ordenado por valor DESC)
        ]
      }
    """
    if tipo not in SCHEMA_RESUMO:
        return {"total_valor": 0.0, "total_linhas": 0, "por_medico": []}
    sheet_name, col_medico, col_valor = SCHEMA_RESUMO[tipo]

    df, eh_clinic_nativo = _ler_df_xlsx(xlsx_path, sheet_name)
    if df is None:
        return {"total_valor": 0.0, "total_linhas": 0, "por_medico": [], "erro": "falha ao ler XLSX"}

    # se for Clínica Exemplo nativo, sobrescreve nomes de coluna pelo schema nativo
    if eh_clinic_nativo:
        col_medico = SCHEMA_CLINIC_NATIVO["medico"]
        col_valor = SCHEMA_CLINIC_NATIVO["valor"]

    if col_medico not in df.columns or col_valor not in df.columns:
        return {
            "total_valor": 0.0,
            "total_linhas": int(len(df)),
            "por_medico": [],
            "erro": f"colunas esperadas nao encontradas: {col_medico}/{col_valor}",
        }

    # normaliza valor (pode vir como string com virgula, ou ja numerico)
    def _to_float(v):
        if v is None:
            return 0.0
        if isinstance(v, (int, float)):
            return float(v) if v == v else 0.0  # NaN check
        s = str(v).strip().replace(".", "").replace(",", ".")
        try:
            return float(s)
        except Exception:
            return 0.0

    df["_valor"] = df[col_valor].apply(_to_float)
    df["_medico"] = df[col_medico].fillna("(sem nome)").astype(str).str.strip()

    grp = df.groupby("_medico").agg(
        linhas=("_valor", "size"),
        valor=("_valor", "sum"),
    ).reset_index()
    grp = grp.sort_values("valor", ascending=False)

    por_medico = [
        {"medico": r["_medico"], "linhas": int(r["linhas"]), "valor": round(float(r["valor"]), 2)}
        for _, r in grp.iterrows()
    ]
    return {
        "total_valor": round(float(df["_valor"].sum()), 2),
        "total_linhas": int(len(df)),
        "por_medico": por_medico,
    }


# ─── Verificacao de qualidade (deteccao de anomalias de extracao) ─────
# Mapa de colunas pra cada tipo (nome no XLSX final, apos extractor)
# CRMs alternativos (codigo interno Clínica Exemplo) que apontam pro CRM canonico no cadastro do bot.
# Quando o XLSX traz o alias, o validador faz lookup transparente pro CRM real.
# Adicionar aqui quando aparecer CRM no XLSX que nao bate com o cadastro mas e o mesmo medico.
CRM_ALIASES = {
    "3198": "10779",  # ROMEU KRAUSE GONCALVES (cirurgia usa 3198, cadastro tem 10779)
}


SCHEMA_QUALIDADE = {
    "glosa": {
        "sheet": "GlosaMédico",
        "paciente": "Nome do Paciente",
        "convenio": "Convênio",
        "procedimento": "Procedimento",
        "crm": None,  # glosa nao tem CRM separado
    },
    "honorarios_consulta": {
        "sheet": "db geral consulta",
        "paciente": "Paciente",
        "convenio": "Convênio",
        "procedimento": "Procedimento",
        "crm": "crm",
    },
    "honorarios_cirurgia": {
        "sheet": "db geral cirurgia",
        "paciente": "Paciente",
        "convenio": "Convênio",
        "procedimento": "Procedimento",
        "crm": "crm",
    },
    "produtividade": {
        "sheet": None,
        "paciente": "Nome Paciente",
        "convenio": "Convênio",
        "procedimento": None,
        "crm": "Código Médico",
    },
}


def _normalizar_nome(s: str) -> str:
    """Normaliza nome pra comparacao: maiusculas, sem acentos, sem pontuacao, sem espacos duplos."""
    import unicodedata
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", str(s))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = s.upper()
    s = "".join(c for c in s if c.isalnum() or c == " ")
    return " ".join(s.split())


def _carregar_medicos_db() -> dict:
    """Retorna mapa crm (str) -> nome do cadastro. Falha silenciosa se DB indisponivel."""
    try:
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(__file__))
        from schema import get_conn
        conn = get_conn()
        rows = conn.execute("SELECT crm, nome FROM medicos").fetchall()
        conn.close()
        return {str(r["crm"]): r["nome"] for r in rows}
    except Exception as e:
        log.warning(f"falha ao carregar medicos do DB: {e}")
        return {}


def corrigir_nome_xlsx(
    job_id: str,
    competencia: str,
    tipo: str,
    crm: Optional[str] = None,
    nome_atual: Optional[str] = None,
    nome_novo: Optional[str] = None,
) -> dict:
    """Edita o XLSX gerado pra trocar nome do medico em linhas que batem com
    filtro (crm OU nome_atual). Sobrescreve no mesmo arquivo.

    Retorna {success, linhas_alteradas, xlsx, resumo_atualizado, qualidade_atualizada}
    """
    if tipo not in SCHEMA_RESUMO:
        raise ValueError(f"tipo invalido: {tipo}")
    if not nome_novo or not nome_novo.strip():
        raise ValueError("nome_novo obrigatorio")
    if not crm and not nome_atual:
        raise ValueError("forneca crm ou nome_atual pra filtrar")

    job_dir = garantir_job_dir(job_id)
    out_dir = os.path.join(job_dir, "output")
    xlsx_path = _localizar_xlsx_gerado(out_dir, tipo, competencia)
    if not xlsx_path:
        return {"success": False, "linhas_alteradas": 0, "erro": "xlsx nao encontrado"}

    sheet_name, col_medico, _ = SCHEMA_RESUMO[tipo]
    col_crm = SCHEMA_QUALIDADE.get(tipo, {}).get("crm")

    from openpyxl import load_workbook
    wb = load_workbook(xlsx_path)
    if sheet_name is None:
        ws = wb.active
    else:
        if sheet_name not in wb.sheetnames:
            wb.close()
            return {"success": False, "linhas_alteradas": 0, "erro": f"sheet '{sheet_name}' nao existe"}
        ws = wb[sheet_name]

    headers = [c.value for c in ws[1]]
    if col_medico not in headers:
        wb.close()
        return {"success": False, "linhas_alteradas": 0, "erro": f"coluna {col_medico} nao existe"}
    idx_nome = headers.index(col_medico) + 1  # openpyxl 1-indexed
    idx_crm = (headers.index(col_crm) + 1) if (col_crm and col_crm in headers) else None

    nome_atual_n = _normalizar_nome(nome_atual) if nome_atual else None
    crm_filtro = str(crm).strip() if crm else None

    linhas_alteradas = 0
    for row in ws.iter_rows(min_row=2):
        match = False
        if crm_filtro and idx_crm:
            cell_val = row[idx_crm - 1].value
            crm_cell = str(cell_val).strip() if cell_val is not None else ""
            # remove ".0" comum quando openpyxl le int como float
            if crm_cell.endswith(".0"):
                crm_cell = crm_cell[:-2]
            if crm_cell == crm_filtro:
                match = True
        elif nome_atual_n:
            cell_val = row[idx_nome - 1].value
            if cell_val and _normalizar_nome(str(cell_val)) == nome_atual_n:
                match = True
        if match:
            row[idx_nome - 1].value = nome_novo.strip()
            linhas_alteradas += 1

    if linhas_alteradas > 0:
        wb.save(xlsx_path)
    wb.close()

    # recalcula resumo e qualidade pra retornar atualizado
    resumo_novo = resumo_por_medico(xlsx_path, tipo)
    qualidade_nova = verificar_qualidade(xlsx_path, tipo)

    return {
        "success": True,
        "linhas_alteradas": linhas_alteradas,
        "xlsx": xlsx_path,
        "resumo": resumo_novo,
        "qualidade": qualidade_nova,
    }


def _validar_crm_x_nome(df, col_crm, col_nome) -> dict:
    """Cruza cada (CRM, Nome) do XLSX contra cadastro do FluxBot.

    Retorna:
      {
        'mismatches': [{crm, nome_xlsx, nome_cadastro, linhas_afetadas}],
        'crms_nao_cadastrados': [{crm, nome_xlsx, linhas_afetadas}],
      }
    """
    if col_crm not in df.columns or col_nome not in df.columns:
        return {"mismatches": [], "crms_nao_cadastrados": []}
    cadastro = _carregar_medicos_db()
    if not cadastro:
        return {"mismatches": [], "crms_nao_cadastrados": []}

    mismatches = {}
    nao_cadastrados = {}
    for _, row in df.iterrows():
        crm_raw = row[col_crm]
        nome_xlsx = row[col_nome]
        if crm_raw in (None, "", 0) or not nome_xlsx:
            continue
        crm = str(crm_raw).strip().replace(".0", "")
        nome_xlsx_n = _normalizar_nome(nome_xlsx)
        if not nome_xlsx_n:
            continue
        # aplica alias se houver (codigo Clínica Exemplo -> CRM canonico)
        crm_lookup = CRM_ALIASES.get(crm, crm)
        nome_db = cadastro.get(crm_lookup)
        if nome_db is None:
            # CRM nao cadastrado — pode ser codigo interno Clínica Exemplo em vez de CRM CFM
            key = (crm, nome_xlsx_n)
            if key not in nao_cadastrados:
                nao_cadastrados[key] = {
                    "crm": crm,
                    "nome_xlsx": str(nome_xlsx).strip(),
                    "linhas_afetadas": 0,
                }
            nao_cadastrados[key]["linhas_afetadas"] += 1
            continue
        nome_db_n = _normalizar_nome(nome_db)
        if nome_xlsx_n != nome_db_n:
            key = (crm, nome_xlsx_n, nome_db_n)
            if key not in mismatches:
                mismatches[key] = {
                    "crm": crm,
                    "nome_xlsx": str(nome_xlsx).strip(),
                    "nome_cadastro": nome_db,
                    "linhas_afetadas": 0,
                }
            mismatches[key]["linhas_afetadas"] += 1
    return {
        "mismatches": list(mismatches.values()),
        "crms_nao_cadastrados": list(nao_cadastrados.values()),
    }


def _detectar_anomalias_texto(serie) -> dict:
    """Retorna dict de flags pra detectar lixo de OCR/parsing em uma serie de strings."""
    import re
    s = serie.fillna("").astype(str).str.strip()
    return {
        "vazios": int((s == "").sum()),
        "curtos": int((s.str.len() < 3).sum()),  # menos de 3 chars = provavelmente truncado
        "com_digitos_no_meio": int(s.str.contains(r"\w\d{3,}\w", regex=True, na=False).sum()),
        "com_chars_estranhos": int(s.str.contains(r"[^\w\sÀ-ÿ.,\-/()'&º°ª°*+]", regex=True, na=False).sum()),
    }


# Padroes que indicam que o "nome do medico" provavelmente eh uma instituicao/empresa,
# nao pessoa fisica. Sinal de bug do extractor pegando header errado.
_PATTERN_NAO_MEDICO = re.compile(
    r"\b(LTDA?|HOSPITAL|CLINICA|CL[ÍI]NICA|ORClínica ExemploDIA|TRAUMATOLOGIA|"
    r"S\.?A\.?|EIRELI|CENTRO|INSTITUTO|ASSOCIA[CÇ][AÃ]O|SOCIEDADE|"
    r"CONSULTORIO|CONSULT[ÓO]RIO|Clínica Exemplo|CNPJ|ME\s*$|EPP\s*$)\b",
    re.IGNORECASE,
)


def _detectar_nomes_suspeitos_medico(serie) -> list:
    """Retorna lista de nomes que parecem ser de instituicao em vez de medico."""
    s = serie.fillna("").astype(str).str.strip()
    # contagem por nome
    vc = s[s != ""].value_counts()
    suspeitos = []
    for nome, count in vc.items():
        if _PATTERN_NAO_MEDICO.search(nome):
            suspeitos.append({"nome": nome, "linhas": int(count), "motivo": "parece instituicao/empresa"})
    return suspeitos


def verificar_qualidade(xlsx_path: str, tipo: str) -> dict:
    """Le o XLSX gerado e roda sanity checks pra detectar anomalias de extracao.

    Retorna:
      {
        'pacientes': {distintos, vazios, lista_top: [(nome, count)], anomalias: dict},
        'convenios': {distintos, vazios, lista_completa: [(nome, count)], anomalias: dict},
        'procedimentos': {distintos, vazios, lista_top: [(nome, count)], anomalias: dict} ou None,
        'alertas': [str, str, ...] — frases curtas com problemas detectados
      }
    """
    if tipo not in SCHEMA_QUALIDADE:
        return {"alertas": [f"tipo desconhecido: {tipo}"]}

    schema = SCHEMA_QUALIDADE[tipo].copy()
    df, eh_clinic_nativo = _ler_df_xlsx(xlsx_path, schema["sheet"])
    if df is None:
        return {"alertas": [f"falha lendo XLSX (sheet '{schema['sheet']}' nao encontrada e fallback Clínica Exemplo nativo falhou tambem)"]}

    # se for Clínica Exemplo nativo, sobrescreve mapeamento de colunas
    if eh_clinic_nativo:
        schema["paciente"] = SCHEMA_CLINIC_NATIVO["paciente"]
        schema["convenio"] = SCHEMA_CLINIC_NATIVO["convenio"]
        schema["procedimento"] = SCHEMA_CLINIC_NATIVO["procedimento"]
        schema["crm"] = SCHEMA_CLINIC_NATIVO["crm"]

    alertas = []
    resultado = {"total_linhas": int(len(df)), "alertas": alertas, "fonte": "tope_nativo" if eh_clinic_nativo else "extractor"}

    def _analisar(col_name, label, top_n=None):
        if not col_name or col_name not in df.columns:
            return None
        s = df[col_name].fillna("").astype(str).str.strip()
        vc = s[s != ""].value_counts()
        top = [{"nome": str(k), "count": int(v)} for k, v in vc.head(top_n or 10).items()]
        anom = _detectar_anomalias_texto(df[col_name])
        # alertas
        if anom["vazios"] > 0:
            alertas.append(f"{anom['vazios']} {label}(s) com campo vazio")
        if anom["curtos"] > 0:
            alertas.append(f"{anom['curtos']} {label}(s) com texto suspeito de truncamento (<3 chars)")
        if anom["com_chars_estranhos"] > 0:
            alertas.append(f"{anom['com_chars_estranhos']} {label}(s) com caracteres incomuns")
        return {
            "distintos": int(len(vc)),
            "vazios": anom["vazios"],
            "lista_top": top,
            "anomalias": anom,
        }

    resultado["pacientes"] = _analisar(schema["paciente"], "paciente", top_n=5)
    resultado["convenios"] = _analisar(schema["convenio"], "convenio", top_n=50)  # convenios sao poucos, mostra todos
    resultado["procedimentos"] = _analisar(schema["procedimento"], "procedimento", top_n=15)

    # alertas adicionais agregados
    if resultado.get("convenios") and resultado["convenios"]["distintos"] > 30:
        alertas.append(f"⚠️ {resultado['convenios']['distintos']} convênios distintos — alto, verifique se não houve fragmentação")

    # checa nomes que parecem ser de instituicao (bug de parsing comum no extractor)
    if tipo in SCHEMA_RESUMO:
        _, col_medico_resumo, _ = SCHEMA_RESUMO[tipo]
        if eh_clinic_nativo:
            col_medico_resumo = SCHEMA_CLINIC_NATIVO["medico"]
        if col_medico_resumo in df.columns:
            nomes_suspeitos = _detectar_nomes_suspeitos_medico(df[col_medico_resumo])
            resultado["medicos_suspeitos"] = nomes_suspeitos
            for s in nomes_suspeitos:
                alertas.append(
                    f"🚨 \"{s['nome']}\" aparece como médico em {s['linhas']} linha(s) — parece instituição (bug do extractor)"
                )

        # cruzamento CRM <-> Nome contra cadastro
        col_crm = schema.get("crm")
        if col_crm:
            val = _validar_crm_x_nome(df, col_crm, col_medico_resumo)
            mismatches = val["mismatches"]
            nao_cad = val["crms_nao_cadastrados"]
            resultado["crm_nome_mismatches"] = mismatches
            resultado["crms_nao_cadastrados"] = nao_cad
            for m in mismatches:
                alertas.append(
                    f"⚠️ CRM {m['crm']} no XLSX aparece como \"{m['nome_xlsx']}\" "
                    f"mas cadastro do bot diz \"{m['nome_cadastro']}\" "
                    f"({m['linhas_afetadas']} linha(s))"
                )
            if nao_cad:
                # agrupa contagem (pode haver muitos)
                total_linhas_orfas = sum(n["linhas_afetadas"] for n in nao_cad)
                alertas.append(
                    f"📋 {len(nao_cad)} CRM(s) no XLSX que NÃO existem no cadastro do bot "
                    f"({total_linhas_orfas} linha(s)) — pode ser código interno Clínica Exemplo em vez de CRM CFM"
                )

    return resultado


def extrair_todos(job_id: str, competencia_yyyy_mm: str) -> dict:
    """Roda os 4 extratores nos PDFs do job. Retorna dict por tipo + sumario."""
    job_dir = garantir_job_dir(job_id)
    pdfs = listar_pdfs(job_dir)
    resultados = {}
    for tipo in EXTRATORES.keys():
        if tipo not in pdfs:
            resultados[tipo] = {
                "tipo": tipo,
                "success": False,
                "linhas": 0,
                "stderr": "pdf nao enviado",
            }
            continue
        resultados[tipo] = extrair_um_tipo(tipo, pdfs[tipo], competencia_yyyy_mm, job_dir)

    sumario = {
        "job_id": job_id,
        "competencia": competencia_yyyy_mm,
        "total_linhas": sum(r["linhas"] for r in resultados.values()),
        "tipos_com_sucesso": [t for t, r in resultados.items() if r["success"]],
        "tipos_com_falha": [t for t, r in resultados.items() if not r["success"]],
    }
    return {**sumario, "resultados": resultados}


# ------------------------------------------------------------
# SharePoint append (reusa append_sharepoint.py do pipeline-tope)
# ------------------------------------------------------------

def append_sharepoint_um_tipo(tipo: str, xlsx_path: str, timeout: int = 60) -> dict:
    """Chama append_sharepoint.py do pipeline-tope via subprocess."""
    if tipo not in EXTRATORES:
        raise ValueError(f"tipo invalido: {tipo}")
    if not os.path.isfile(xlsx_path):
        raise FileNotFoundError(xlsx_path)

    # script roda via Docker — mesmo container, com .env com Azure creds
    pipeline_dir = os.path.expanduser("~/pipeline-tope")
    if not os.path.isdir(pipeline_dir):
        # fallback: tenta path relativo (pra rodar testes locais no Mac)
        pipeline_dir = os.path.abspath(os.path.join(
            os.path.dirname(__file__), "..", "..", "pipeline-tope"
        ))

    # Vamos invocar o script docker run com volume montado no diretorio do xlsx
    xlsx_dir = os.path.dirname(xlsx_path)
    xlsx_filename = os.path.basename(xlsx_path)

    cmd = [
        "docker", "run", "--rm",
        "-v", f"{xlsx_dir}:/data",
        "-v", f"{pipeline_dir}/.env:/app/.env",
        DOCKER_IMAGE,
        "python", "append_sharepoint.py",
        "--tipo", tipo,
        "--new-file", f"/data/{xlsx_filename}",
    ]
    log.info(f"running: {' '.join(cmd)}")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"tipo": tipo, "success": False, "stderr": f"TIMEOUT apos {timeout}s"}

    return {
        "tipo": tipo,
        "success": proc.returncode == 0,
        "stdout": (proc.stdout or "")[-2000:],
        "stderr": (proc.stderr or "")[-2000:],
        "returncode": proc.returncode,
    }


def append_sharepoint_todos(job_id: str, competencia_yyyy_mm: str) -> dict:
    """Envia todos os XLSX gerados pro SharePoint."""
    job_dir = garantir_job_dir(job_id)
    resultados = {}
    for tipo in EXTRATORES.keys():
        xlsx_path = os.path.join(job_dir, f"{tipo}_{competencia_yyyy_mm}.xlsx")
        if not os.path.isfile(xlsx_path):
            resultados[tipo] = {"tipo": tipo, "success": False, "stderr": "xlsx nao encontrado"}
            continue
        resultados[tipo] = append_sharepoint_um_tipo(tipo, xlsx_path)

    return {
        "job_id": job_id,
        "competencia": competencia_yyyy_mm,
        "tipos_com_sucesso": [t for t, r in resultados.items() if r["success"]],
        "tipos_com_falha": [t for t, r in resultados.items() if not r["success"]],
        "resultados": resultados,
    }


# ------------------------------------------------------------
# Atualizar DB do FluxBot (reusa db/atualizar_db_sharepoint.py)
# ------------------------------------------------------------

def atualizar_db_completo(timeout: int = 300) -> dict:
    """Roda db/atualizar_db_sharepoint.py via subprocess.
    Importa Master Excel mais recente do SharePoint pro medicos.db do FluxBot.
    """
    script = os.path.join(os.path.dirname(__file__), "atualizar_db_sharepoint.py")
    if not os.path.isfile(script):
        return {"success": False, "stderr": f"script nao encontrado: {script}"}

    # roda com o mesmo python (venv do FluxBot)
    cmd = [sys.executable, script]
    log.info(f"running: {' '.join(cmd)}")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"success": False, "stderr": f"TIMEOUT apos {timeout}s"}

    return {
        "success": proc.returncode == 0,
        "stdout": (proc.stdout or "")[-4000:],
        "stderr": (proc.stderr or "")[-2000:],
        "returncode": proc.returncode,
    }
