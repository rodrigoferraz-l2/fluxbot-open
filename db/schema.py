import sqlite3
import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

DB_PATH = os.environ.get(
    "DB_PATH",
    os.path.join(os.path.dirname(__file__), "medicos.db")
)


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    # WAL mode: permite leitura e escrita simultâneas (evita "database is locked" com webhooks concorrentes)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS medicos (
            crm          TEXT PRIMARY KEY,
            nome         TEXT NOT NULL,
            telefone     TEXT NOT NULL,
            link_powerbi  TEXT,
            rateio_fixo   REAL NOT NULL DEFAULT 0,  -- reservado para rateio individualizado futuro;
                                                     -- hoje o rateio é per capita via planilha Rateio{MMAA}.xlsx
            ativo         INTEGER NOT NULL DEFAULT 1,
            whatsapp_jid  TEXT,
            apresentacao_enviada INTEGER NOT NULL DEFAULT 0,  -- 1 após enviar a primeira mensagem de boas-vindas
            sexo          TEXT NOT NULL DEFAULT 'M',  -- 'M' ou 'F' — define tratamento (Dr./Dra.)
            notas         TEXT  -- contexto pessoal/operacional que o bot considera (ex: "está de férias em junho")
        );

        CREATE TABLE IF NOT EXISTS procedimentos (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            crm             TEXT NOT NULL,
            competencia     TEXT NOT NULL,   -- YYYY-MM
            tipo            TEXT NOT NULL,   -- 'cirurgia' ou 'consulta'
            data_realizacao TEXT,            -- YYYY-MM-DD
            cod_paciente    TEXT,
            paciente        TEXT,
            atendimento     TEXT,
            convenio        TEXT,
            cod_proc        TEXT,
            procedimento    TEXT,
            qtd             INTEGER NOT NULL DEFAULT 1,
            vlr_repasse     REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (crm) REFERENCES medicos(crm)
        );

        CREATE INDEX IF NOT EXISTS idx_proc_crm_comp ON procedimentos(crm, competencia);
        CREATE INDEX IF NOT EXISTS idx_proc_paciente  ON procedimentos(paciente);

        CREATE TABLE IF NOT EXISTS glosas (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            crm         TEXT NOT NULL,
            competencia TEXT NOT NULL,   -- YYYY-MM (Comp. Visual — mês que aparece no repasse)
            atendimento TEXT,
            paciente    TEXT,
            convenio    TEXT,
            grupo       TEXT,
            procedimento TEXT,
            motivo      TEXT,
            vlr_base    REAL NOT NULL DEFAULT 0,
            vlr_desconto REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (crm) REFERENCES medicos(crm)
        );

        CREATE INDEX IF NOT EXISTS idx_glosas_crm_comp ON glosas(crm, competencia);

        CREATE TABLE IF NOT EXISTS repasses (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            crm               TEXT NOT NULL,
            competencia       TEXT NOT NULL,   -- YYYY-MM: competência do faturamento hospitalar
            mes_referencia    TEXT NOT NULL,   -- YYYY-MM: mês a que o repasse se refere (mês anterior ao envio)
            vlr_produtividade REAL NOT NULL DEFAULT 0,
            vlr_cirurgia      REAL NOT NULL DEFAULT 0,
            vlr_consulta      REAL NOT NULL DEFAULT 0,
            vlr_bruto         REAL NOT NULL DEFAULT 0,
            vlr_imposto       REAL NOT NULL DEFAULT 0,
            vlr_rateio        REAL NOT NULL DEFAULT 0,
            vlr_glosa         REAL NOT NULL DEFAULT 0,  -- desconto individual por competência
            vlr_liquido       REAL NOT NULL DEFAULT 0,
            num_procedimentos INTEGER NOT NULL DEFAULT 0,  -- cirurgias + consultas + produtividade
            variacao_pct      REAL,            -- NULL se não há mês anterior
            mensagem_enviada  INTEGER NOT NULL DEFAULT 0,
            data_envio        TEXT,            -- ISO datetime do envio
            UNIQUE (crm, competencia),
            FOREIGN KEY (crm) REFERENCES medicos(crm)
        );

        -- Staging da competência PRELIMINAR (sem rateio): espelho de `repasses`.
        -- A competência sem rateio entra AQUI, nunca em `repasses` — o bot lê só
        -- `repasses`, então nunca mostra ao médico um líquido que vai cair quando
        -- o rateio entrar. O gestor a vê no FluxBoard (supabase_sync lê desta
        -- tabela quando status='preliminar'). Ao finalizar, a competência é
        -- reimportada em `repasses` e removida daqui.
        CREATE TABLE IF NOT EXISTS repasses_preliminar (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            crm               TEXT NOT NULL,
            competencia       TEXT NOT NULL,
            mes_referencia    TEXT NOT NULL,
            vlr_produtividade REAL NOT NULL DEFAULT 0,
            vlr_cirurgia      REAL NOT NULL DEFAULT 0,
            vlr_consulta      REAL NOT NULL DEFAULT 0,
            vlr_bruto         REAL NOT NULL DEFAULT 0,
            vlr_imposto       REAL NOT NULL DEFAULT 0,
            vlr_rateio        REAL NOT NULL DEFAULT 0,
            vlr_glosa         REAL NOT NULL DEFAULT 0,
            vlr_liquido       REAL NOT NULL DEFAULT 0,
            num_procedimentos INTEGER NOT NULL DEFAULT 0,
            variacao_pct      REAL,
            mensagem_enviada  INTEGER NOT NULL DEFAULT 0,
            data_envio        TEXT,
            UNIQUE (crm, competencia),
            FOREIGN KEY (crm) REFERENCES medicos(crm)
        );
    """)
    conn.commit()

    # Migrações incrementais — ADD COLUMN é idempotente via try/except
    _migrar(conn)
    try:
        from .procedimento_reference import ensure_columns
    except ImportError:
        from procedimento_reference import ensure_columns
    ensure_columns(conn)
    conn.commit()

    conn.close()


def _migrar(conn):
    """Aplica migrações de schema em bancos existentes."""
    migrações = [
        "ALTER TABLE medicos ADD COLUMN whatsapp_jid TEXT",
        "ALTER TABLE medicos ADD COLUMN apresentacao_enviada INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE medicos ADD COLUMN sexo TEXT NOT NULL DEFAULT 'M'",
        "ALTER TABLE medicos ADD COLUMN notas TEXT",  # contexto livre que o bot considera ao responder (preferências, datas, observações)
        """CREATE TABLE IF NOT EXISTS glosas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            crm TEXT NOT NULL, competencia TEXT NOT NULL,
            atendimento TEXT, paciente TEXT, convenio TEXT,
            grupo TEXT, procedimento TEXT, motivo TEXT,
            vlr_base REAL NOT NULL DEFAULT 0,
            vlr_desconto REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (crm) REFERENCES medicos(crm))""",
        "CREATE INDEX IF NOT EXISTS idx_glosas_crm_comp ON glosas(crm, competencia)",
    ]
    for sql in migrações:
        try:
            conn.execute(sql)
            conn.commit()
        except Exception:
            pass  # coluna já existe


if __name__ == "__main__":
    init_db()
    print(f"Banco criado em: {DB_PATH}")
