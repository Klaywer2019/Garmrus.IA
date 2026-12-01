from contextlib import asynccontextmanager
import asyncio
import logging
import os
import re
import sqlite3
from typing import Set

from fastapi import Depends, FastAPI, Header, HTTPException, Path, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator

from backend.automacao.kamino_bot import executar_robo_kamino

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("garmrus.security")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_NAME = os.path.join(BASE_DIR, "garmrus.db")
SCHEMA_PATH = os.path.join(BASE_DIR, "schema.sql")

API_KEY = os.getenv("GARMRUS_API_KEY", "dev-trocar-chave-em-producao")

automacoes_ativas: Set[str] = set()
tarefas_em_andamento: Set[asyncio.Task] = set()

TEXTO_SEGURO_REGEX = re.compile(r"^[\w\sÀ-ÿ.\-&/]{2,120}$")


def inicializar_banco() -> None:
    if os.path.exists(SCHEMA_PATH):
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            script_sql = f.read()
        with sqlite3.connect(DB_NAME, timeout=10) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            cursor = conn.cursor()
            cursor.executescript(script_sql)
            conn.commit()
        logger.info("Banco de dados inicializado com sucesso.")


def exigir_api_key(x_api_key: str = Header(..., alias="X-API-Key")) -> None:
    if not API_KEY or x_api_key != API_KEY:
        logger.warning("Tentativa de acesso bloqueada: X-API-Key inválida.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Acesso não autorizado.",
        )


def _validar_texto_seguro(valor: str, campo: str) -> str:
    limpo = " ".join(valor.strip().split())
    if not TEXTO_SEGURO_REGEX.match(limpo):
        raise ValueError(f"{campo} contém caracteres inválidos ou tamanho fora do padrão.")
    return limpo


class ClienteRequest(BaseModel):
    nome_cliente: str = Field(..., min_length=2, max_length=120)
    banco: str = Field(..., min_length=2, max_length=120)

    @field_validator("nome_cliente")
    @classmethod
    def validar_nome_cliente(cls, v: str) -> str:
        return _validar_texto_seguro(v, "nome_cliente")

    @field_validator("banco")
    @classmethod
    def validar_banco(cls, v: str) -> str:
        return _validar_texto_seguro(v, "banco")


def _ao_finalizar_tarefa(task: asyncio.Task, chave_cliente: str) -> None:
    automacoes_ativas.discard(chave_cliente)
    tarefas_em_andamento.discard(task)
    try:
        exc = task.exception()
        if exc is not None:
            logger.error("Falha na automação em segundo plano para %s: %s", chave_cliente, exc)
    except asyncio.CancelledError:
        logger.warning("Automação cancelada para %s.", chave_cliente)


@asynccontextmanager
async def lifespan(app: FastAPI):
    inicializar_banco()
    if API_KEY == "dev-trocar-chave-em-producao":
        logger.warning("Usando GARMRUS_API_KEY padrão de desenvolvimento. Defina uma chave forte no ambiente!")
    yield


app = FastAPI(
    title="Garmrus.IA - Sistema de Automação de Comprovantes",
    version="2.0.0",
    description="Backend oficial integrado para gestão de clientes e automação bancária.",
    lifespan=lifespan,
)
HTML_INTERFACE = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Garmrus.IA — Painel Operacional</title>
  <style>
    :root {
      --bg: #0b0d12;
      --card: #131722;
      --border: #232a3b;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --accent: #7c3aed;
      --accent-hover: #6d28d9;
      --ok-bg: rgba(16, 185, 129, 0.14);
      --ok-text: #34d399;
      --err-bg: rgba(239, 68, 68, 0.14);
      --err-text: #f87171;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Segoe UI, Roboto, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      min-height: 100vh;
      padding: 24px;
    }
    .container {
      max-width: 780px;
      margin: 0 auto;
    }
    .header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 24px;
      flex-wrap: wrap;
    }
    .title h1 {
      margin: 0;
      font-size: 1.5rem;
      letter-spacing: 0.3px;
    }
    .title p {
      margin: 4px 0 0;
      color: var(--muted);
      font-size: 0.9rem;
    }
    .badge-online {
      background: var(--ok-bg);
      color: var(--ok-text);
      border: 1px solid rgba(52, 211, 153, 0.35);
      padding: 6px 12px;
      border-radius: 999px;
      font-size: 0.82rem;
      font-weight: 600;
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 16px;
      margin-bottom: 18px;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 20px;
    }
    .card h2 {
      margin: 0 0 14px;
      font-size: 1.05rem;
    }
    label {
      display: block;
      font-size: 0.85rem;
      color: var(--muted);
      margin-bottom: 6px;
      margin-top: 12px;
    }
    label:first-of-type { margin-top: 0; }
    input {
      width: 100%;
      padding: 10px 12px;
      border-radius: 9px;
      border: 1px solid var(--border);
      background: #0d1018;
      color: var(--text);
      font-size: 0.95rem;
      outline: none;
    }
    input:focus {
      border-color: var(--accent);
    }
    button {
      margin-top: 16px;
      width: 100%;
      padding: 11px 14px;
      border: none;
      border-radius: 9px;
      background: var(--accent);
      color: #fff;
      font-weight: 600;
      font-size: 0.95rem;
      cursor: pointer;
      transition: background 0.15s ease;
    }
    button:hover { background: var(--accent-hover); }
    .status-box {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px 20px;
    }
    .status-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 8px;
    }
    .pill {
      font-size: 0.78rem;
      font-weight: 700;
      padding: 4px 10px;
      border-radius: 999px;
    }
    .pill.ok { background: var(--ok-bg); color: var(--ok-text); }
    .pill.err { background: var(--err-bg); color: var(--err-text); }
    .pill.idle { background: rgba(156, 163, 175, 0.14); color: var(--muted); }
    #status-texto {
      margin: 0;
      font-size: 0.95rem;
      line-height: 1.45;
    }
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <div class="title">
        <h1>Garmrus.IA</h1>
        <p>Gestão de clientes, boletos e automação de comprovantes</p>
      </div>
      <span class="badge-online">● Sistema Online</span>
    </div>

    <div class="card" style="margin-bottom: 16px;">
      <h2>Chave de Acesso da Sessão</h2>
      <label for="api-key">Chave de API (X-API-Key)</label>
      <input id="api-key" type="password" placeholder="Cole sua chave de acesso" oninput="salvarChave()" />
    </div>

    <div class="grid">
      <div class="card">
        <h2>Cadastrar Cliente</h2>
        <label for="nome-cliente">Nome do Cliente</label>
        <input id="nome-cliente" type="text" placeholder="Ex.: João Silva" />

        <label for="banco-cliente">Instituição / Banco</label>
        <input id="banco-cliente" type="text" placeholder="Ex.: Nubank" />

        <button type="button" onclick="cadastrarCliente()">Salvar Cliente</button>
      </div>

      <div class="card">
        <h2>Executar Automação</h2>
        <label for="alvo-cliente">Cliente para Processar</label>
        <input id="alvo-cliente" type="text" placeholder="Ex.: João Silva" />

        <button type="button" onclick="executarAutomacao()">Iniciar Processamento</button>
      </div>
    </div>

    <div class="status-box">
      <div class="status-header">
        <strong>Retorno do Sistema</strong>
        <span id="status-pill" class="pill idle">Aguardando</span>
      </div>
      <p id="status-texto">Nenhuma operação realizada nesta sessão.</p>
    </div>
  </div>
<script>
    const inputChave = document.getElementById("api-key");
    const chaveSalva = sessionStorage.getItem("garmrus_api_key");
    if (chaveSalva) {
      inputChave.value = chaveSalva;
    }

    function salvarChave() {
      sessionStorage.setItem("garmrus_api_key", inputChave.value.trim());
    }

    function atualizarFeedback(tipo, rotulo, mensagem) {
      const pill = document.getElementById("status-pill");
      const texto = document.getElementById("status-texto");
      pill.className = "pill " + tipo;
      pill.textContent = rotulo;
      texto.textContent = mensagem;
    }

    async function cadastrarCliente() {
      const nome = document.getElementById("nome-cliente").value.trim();
      const banco = document.getElementById("banco-cliente").value.trim();
      const apiKey = inputChave.value.trim();

      if (!nome || !banco) {
        atualizarFeedback("err", "Atenção", "Preencha o nome do cliente e o banco antes de salvar.");
        return;
      }

      try {
        const resp = await fetch("/cadastrar-cliente", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-API-Key": apiKey
          },
          body: JSON.stringify({ nome_cliente: nome, banco: banco })
        });
        const data = await resp.json();
        if (!resp.ok) {
          atualizarFeedback("err", "Bloqueado", data.detail || "Não foi possível cadastrar o cliente.");
          return;
        }
        atualizarFeedback("ok", "Concluído", data.mensagem || "Cliente cadastrado com sucesso.");
        document.getElementById("alvo-cliente").value = nome;
      } catch {
        atualizarFeedback("err", "Erro", "Falha de comunicação com o servidor local.");
      }
    }

    async function executarAutomacao() {
      const alvo = document.getElementById("alvo-cliente").value.trim();
      const apiKey = inputChave.value.trim();

      if (!alvo) {
        atualizarFeedback("err", "Atenção", "Informe o nome do cliente para iniciar a automação.");
        return;
      }

      try {
        const resp = await fetch("/executar-automacao/" + encodeURIComponent(alvo), {
          method: "POST",
          headers: {
            "X-API-Key": apiKey
          }
        });
        const data = await resp.json();
        if (!resp.ok) {
          atualizarFeedback("err", "Aviso", data.detail || "Não foi possível iniciar a automação.");
          return;
        }
        atualizarFeedback("ok", "Em execução", data.mensagem || "Automação iniciada.");
      } catch {
        atualizarFeedback("err", "Erro", "Falha de comunicação com o servidor local.");
      }
    }
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def home():
    return HTML_INTERFACE


@app.post(
    "/cadastrar-cliente",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(exigir_api_key)],
)
def cadastrar_cliente(dados: ClienteRequest):
    try:
        with sqlite3.connect(DB_NAME, timeout=10) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR IGNORE INTO clientes (nome, banco) VALUES (?, ?)",
                (dados.nome_cliente, dados.banco),
            )
            conn.commit()
        return {
            "status": "sucesso",
            "mensagem": f"Cliente {dados.nome_cliente} registrado com sucesso!",
        }
    except sqlite3.Error as e:
        logger.error("Erro de banco ao cadastrar cliente: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro interno ao registrar o cliente.",
        )


@app.post(
    "/executar-automacao/{nome_cliente}",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(exigir_api_key)],
)
async def disparar_automacao(
    nome_cliente: str = Path(..., min_length=2, max_length=120),
):
    try:
        cliente_limpo = _validar_texto_seguro(nome_cliente, "nome_cliente")
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )

    chave_cliente = cliente_limpo.lower()
    if chave_cliente in automacoes_ativas:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe uma automação em andamento para este cliente.",
        )

    try:
        automacoes_ativas.add(chave_cliente)
        task = asyncio.create_task(executar_robo_kamino(cliente_limpo))
        tarefas_em_andamento.add(task)
        task.add_done_callback(lambda t, k=chave_cliente: _ao_finalizar_tarefa(t, k))
        return {
            "status": "sucesso",
            "mensagem": f"Automação iniciada em segundo plano para o cliente: {cliente_limpo}!",
        }
    except Exception as e:
        automacoes_ativas.discard(chave_cliente)
        logger.error("Erro ao disparar automação para %s: %s", cliente_limpo, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Não foi possível iniciar a automação no momento.",
        )