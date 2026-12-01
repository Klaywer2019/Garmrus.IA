from contextlib import asynccontextmanager
import asyncio
import logging
import os
import re
import sqlite3
from typing import Set

from fastapi import Depends, FastAPI, Header, HTTPException, Path, status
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

# Configure GARMRUS_API_KEY nas variáveis de ambiente do Windows antes de ir pra produção
API_KEY = os.getenv("GARMRUS_API_KEY", "dev-trocar-chave-em-producao")

# Controle simples em memória para evitar dois robôs rodando pro mesmo cliente ao mesmo tempo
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


@app.get("/")
def home():
    return {
        "status": "online",
        "sistema": "Garmrus.IA",
        "mensagem": "Arquivo principal ativo e operacional!",
    }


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
