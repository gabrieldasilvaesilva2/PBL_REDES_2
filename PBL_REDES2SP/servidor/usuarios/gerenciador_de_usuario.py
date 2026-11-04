"""
Gerenciador dos JSONs de perfil (motorista e passageiro).

Cada usuário tem UM arquivo, cujo nome é o SHA-256 do e-mail:
    jsons_motoristas/<hash>.json   e   jsons_pasageiros/<hash>.json

Dentro dele ficam:
    "perfil"            -> dados cadastrais
    "corridas_ativas"   -> viagens/caronas que ainda valem
    "historico_corridas"-> TODAS as viagens/caronas (ativas e inativas), cada uma com "status"

Regras de concorrência:
  * um lock por usuário (chave = (tipo, hash));
  * toda escrita é atômica (grava num .tmp e troca com os.replace), então
    quem lê nunca enxerga um JSON pela metade;
  * ordem global de locks (para nunca dar deadlock): primeiro os locks das
    CARONAS (ordenados por id), depois os locks dos USUÁRIOS (ordenados).
"""
import copy
import hashlib
import json
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime

DIRETORIO_ATUAL = os.path.dirname(os.path.abspath(__file__))
# Fase 2: cada servidor tem a SUA pasta de dados (definida em servidor.py pela variável PASTA_DADOS)
PASTA_DADOS = os.environ.get("PASTA_DADOS", DIRETORIO_ATUAL)
PASTAS_USUARIOS = {
    "motorista": os.path.join(PASTA_DADOS, "jsons_motoristas"),
    "passageiro": os.path.join(PASTA_DADOS, "jsons_pasageiros"),
}
for _pasta in PASTAS_USUARIOS.values():
    os.makedirs(_pasta, exist_ok=True)

_REGEX_HASH = re.compile(r"^[0-9a-f]{64}$")

# Um lock por usuário
_locks_usuarios = {}
_lock_do_dicionario = threading.Lock()


# ---------------------------------------------------------------- utilidades
def gerar_hash_email(email):
    email_limpo = email.strip().lower()
    return hashlib.sha256(email_limpo.encode("utf-8")).hexdigest()


def agora_iso():
    return datetime.now().isoformat(timespec="seconds")


def novo_id():
    return str(uuid.uuid4())


def escrever_json_atomico(caminho, dados):
    """Grava em arquivo temporário e troca de uma vez (leitores nunca veem JSON truncado)."""
    tmp = f"{caminho}.{uuid.uuid4().hex}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=4)
        f.flush()
    # No Windows o replace pode falhar se alguém estiver lendo o arquivo naquele instante
    for tentativa in range(20):
        try:
            os.replace(tmp, caminho)
            return
        except PermissionError:
            time.sleep(0.01 * (tentativa + 1))
    os.replace(tmp, caminho)


def criar_json_exclusivo(caminho, dados):
    """Cria o arquivo já completo e só se ele ainda não existir. Retorna False se já existia."""
    tmp = f"{caminho}.{uuid.uuid4().hex}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=4)
        f.flush()
    try:
        os.link(tmp, caminho)      # atômico: falha se o destino já existe
        return True
    except FileExistsError:
        return False
    finally:
        os.remove(tmp)


def ler_json(caminho):
    """Lê um JSON. Retorna None se o arquivo não existir."""
    for tentativa in range(10):
        try:
            with open(caminho, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except (PermissionError, json.JSONDecodeError):
            time.sleep(0.01 * (tentativa + 1))
    with open(caminho, "r", encoding="utf-8") as f:
        return json.load(f)


# -------------------------------------------------------------------- locks
def obter_lock_usuario(tipo, hash_email):
    chave = (tipo, hash_email)
    with _lock_do_dicionario:
        if chave not in _locks_usuarios:
            _locks_usuarios[chave] = threading.Lock()
        return _locks_usuarios[chave]


@contextmanager
def lock_usuarios(*usuarios):
    """Trava vários usuários de uma vez, sempre na mesma ordem. usuarios = (tipo, hash), ..."""
    chaves = sorted(set(usuarios))
    locks = [obter_lock_usuario(t, h) for t, h in chaves]
    for lk in locks:
        lk.acquire()
    try:
        yield
    finally:
        for lk in reversed(locks):
            lk.release()


# ------------------------------------------------------------ arquivo do user
def caminho_usuario(tipo, hash_email):
    tipo = (tipo or "").lower()
    if tipo not in PASTAS_USUARIOS:
        raise ValueError("tipo_usuario inválido.")
    if not isinstance(hash_email, str) or not _REGEX_HASH.match(hash_email):
        raise ValueError("hash_email inválido.")
    return os.path.join(PASTAS_USUARIOS[tipo], f"{hash_email}.json")


def _normalizar(dados):
    """Garante as chaves e conserta o arquivo legado (typo 'coridas_ativas')."""
    dados.setdefault("perfil", {})
    ativas = dados.setdefault("corridas_ativas", [])
    historico = dados.setdefault("historico_corridas", [])

    legado = dados.pop("coridas_ativas", [])
    for item in legado:
        if item not in ativas:
            ativas.append(item)

    for reg in ativas:
        reg.setdefault("status", "ativa")
        if "ids_caronas" not in reg and reg.get("id_carona"):
            reg["ids_caronas"] = [reg["id_carona"]]
    ids_ativos = {reg.get("id_carona") for reg in ativas}
    for reg in historico:
        if "ids_caronas" not in reg and reg.get("id_carona"):
            reg["ids_caronas"] = [reg["id_carona"]]
        if "status" not in reg:
            reg["status"] = "ativa" if reg.get("id_carona") in ids_ativos else "encerrada"
    return dados


def ler_usuario(tipo, hash_email):
    """Lê e normaliza o perfil. None se não existir. (Não trava: use dentro de lock_usuarios ao alterar.)"""
    dados = ler_json(caminho_usuario(tipo, hash_email))
    if dados is None:
        return None
    return _normalizar(dados)


def salvar_usuario(tipo, hash_email, dados):
    escrever_json_atomico(caminho_usuario(tipo, hash_email), dados)


# -------------------------------------------------- registros (ativas/histórico)
def _corresponde(registro, id_carona=None, id_reserva=None):
    if id_reserva is not None and registro.get("id_reserva") is not None:
        return registro.get("id_reserva") == id_reserva
    if id_carona is not None:
        return registro.get("id_carona") == id_carona or id_carona in registro.get("ids_caronas", [])
    return False


def adicionar_registro(dados, registro):
    """Coloca o registro nas ativas E no histórico (cópias independentes)."""
    registro.setdefault("status", "ativa")
    dados["corridas_ativas"].append(copy.deepcopy(registro))
    dados["historico_corridas"].append(copy.deepcopy(registro))


def encerrar_registros(dados, novo_status, id_carona=None, id_reserva=None, extra=None):
    """
    Tira das ATIVAS e marca no HISTÓRICO (status != 'ativa') tudo que casa com a carona/reserva.
    Retorna a lista dos registros que estavam ativos (para a cascata saber o que liberar).
    """
    encerrados, restantes = [], []
    for reg in dados["corridas_ativas"]:
        if _corresponde(reg, id_carona, id_reserva):
            encerrados.append(reg)
        else:
            restantes.append(reg)
    dados["corridas_ativas"] = restantes

    for reg in dados["historico_corridas"]:
        if reg.get("status", "ativa") == "ativa" and _corresponde(reg, id_carona, id_reserva):
            reg["status"] = novo_status
            reg["encerrada_em"] = agora_iso()
            if extra:
                reg.update(copy.deepcopy(extra))
    return encerrados


# ------------------------------------------------------- porta de entrada simples
def escrita_cliente(acao, dado):
    """
    Operações de um único usuário, sempre protegidas pelo lock dele.
      ADICIONAR_HISTORICO_E_ATIVAS | RETORNAR_CARONAS | VER_HISTORICO
    (A cascata motorista + passageiros fica em cancelar_viagem.py.)
    """
    tipo_usuario = (dado.get("tipo_usuario") or "").lower()
    hash_email = dado.get("hash_email")
    if not tipo_usuario:
        return False, "Erro: tipo_usuario não informado."
    if not hash_email:
        return False, "Erro: hash_email não informado."

    try:
        caminho_usuario(tipo_usuario, hash_email)
    except ValueError as e:
        return False, f"Erro: {e}"

    with lock_usuarios((tipo_usuario, hash_email)):
        dados_usuario = ler_usuario(tipo_usuario, hash_email)
        if dados_usuario is None:
            return False, "Erro: Arquivo do usuário não encontrado."

        if acao == "ADICIONAR_HISTORICO_E_ATIVAS":
            registro = dado.get("registro")
            if not registro:
                return False, "Erro: Registro não fornecido."
            adicionar_registro(dados_usuario, registro)
            salvar_usuario(tipo_usuario, hash_email, dados_usuario)
            return True, "Escrita realizada com sucesso!"

        if acao == "RETORNAR_CARONAS":
            return True, dados_usuario["corridas_ativas"]

        if acao == "VER_HISTORICO":
            return True, dados_usuario["historico_corridas"]

    return False, f"Erro: Ação '{acao}' não reconhecida."
