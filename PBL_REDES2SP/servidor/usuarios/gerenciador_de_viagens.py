"""
Armazenamento DESCENTRALIZADO das viagens (substitui o antigo JSON global).

  usuarios/caronas_ativas/<id_carona>.json   -> uma carona = um arquivo = um lock

Duas caronas diferentes nunca disputam o mesmo lock; só quem mexe na MESMA
carona espera. Leituras (busca) não travam: a escrita é atômica.
Para operações que tocam mais de uma carona (conexões) use lock_caronas([...]),
que sempre trava em ordem de id (sem deadlock).
"""
import json
import os
import re
import threading
from contextlib import contextmanager

from p2p.config_rede import SERVIDOR_ID
from p2p.fechadura_prioritaria import FechaduraPrioritaria
from .gerenciador_de_usuario import DIRETORIO_ATUAL, PASTA_DADOS, escrever_json_atomico, ler_json

PASTA_CARONAS = os.path.join(PASTA_DADOS, "caronas_ativas")
os.makedirs(PASTA_CARONAS, exist_ok=True)

_REGEX_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_locks_caronas = {}
_lock_do_dicionario = threading.Lock()


def id_carona_valido(id_carona):
    return isinstance(id_carona, str) and bool(_REGEX_ID.match(id_carona))


def obter_lock_carona(id_carona):
    with _lock_do_dicionario:
        if id_carona not in _locks_caronas:
            # Fechadura com fila: quem tem menor (relógio lógico, servidor) passa primeiro
            _locks_caronas[id_carona] = FechaduraPrioritaria()
        return _locks_caronas[id_carona]


@contextmanager
def lock_caronas(ids):
    ordenados = sorted(set(ids))
    locks = [obter_lock_carona(i) for i in ordenados]
    for lk in locks:
        lk.acquire()
    try:
        yield
    finally:
        for lk in reversed(locks):
            lk.release()


def caminho_carona(id_carona):
    if not id_carona_valido(id_carona):
        raise ValueError("id_carona inválido.")
    return os.path.join(PASTA_CARONAS, f"{id_carona}.json")


def ler_carona(id_carona):
    if not id_carona_valido(id_carona):
        return None
    return ler_json(caminho_carona(id_carona))


def salvar_carona(id_carona, dados):
    escrever_json_atomico(caminho_carona(id_carona), dados)


def carona_existe(id_carona):
    return id_carona_valido(id_carona) and os.path.exists(caminho_carona(id_carona))


def apagar_carona(id_carona):
    try:
        os.remove(caminho_carona(id_carona))
        return True
    except FileNotFoundError:
        return False


def listar_caronas_ativas():
    """{id_carona: dados} lendo a pasta (sem lock: cada arquivo é gravado atomicamente)."""
    caronas = {}
    try:
        nomes = os.listdir(PASTA_CARONAS)
    except FileNotFoundError:
        return caronas
    for nome in nomes:
        if not nome.endswith(".json"):
            continue
        try:
            dados = ler_json(os.path.join(PASTA_CARONAS, nome))
        except (json.JSONDecodeError, OSError):
            continue
        if dados:
            dados.setdefault("servidor", SERVIDOR_ID)   # de qual servidor é a carona (usado na busca P2P)
            caronas[nome[:-5]] = dados
    return caronas


# ------------------------------------------------------------ cálculo por trecho
def nomes_trechos(rota, idx_origem, idx_destino):
    return [f"{rota[i]} -> {rota[i + 1]}" for i in range(idx_origem, idx_destino)]


def resumo_perna(carona, origem, destino):
    """
    Valida e resume um pedaço (origem -> destino) de UMA carona, com todos os dados de exibição.
    Retorna (perna, None) ou (None, mensagem_de_erro).
    """
    rota = carona.get("rota", [])
    if origem not in rota or destino not in rota:
        return None, "Erro: Rota da carona foi alterada."
    i, j = rota.index(origem), rota.index(destino)
    if i >= j:
        return None, "Erro: Trecho inválido (origem depois do destino)."

    trechos = nomes_trechos(rota, i, j)
    vagas_map = carona.get("vagas_por_trecho", {})
    precos = carona.get("precos_trechos", {})
    vagas = [vagas_map.get(t, 0) for t in trechos]
    lotado = next((t for t in trechos if vagas_map.get(t, 0) <= 0), None)
    horarios = carona.get("horarios_trechos", {})
    pontos = carona.get("pontos_parada", {})

    return {
        "id_carona": carona.get("id_carona"),
        "servidor": carona.get("servidor") or SERVIDOR_ID,
        "motorista": carona.get("motorista"),
        "carro": carona.get("carro"),
        "cor_carro": carona.get("cor_carro"),
        "data": carona.get("data"),
        "trecho": f"{origem} até {destino}",
        "trechos": trechos,
        "horarios": {c: horarios.get(c) for c in rota[i:j + 1]},
        "pontos_parada": {c: pontos.get(c) for c in rota[i:j + 1]},
        "preco": sum(precos.get(t, 0.0) for t in trechos),
        "vagas_disponiveis": min(vagas) if vagas else 0,
        "trecho_lotado": lotado,
    }, None


def liberar_vaga_local(id_carona, email_hash, id_reserva=None):
    """Tira o passageiro de uma carona DESTE servidor e devolve as vagas. Idempotente."""
    with lock_caronas([id_carona]):
        carona = ler_carona(id_carona)
        if carona and remover_passageiro(carona, email_hash, id_reserva):
            salvar_carona(id_carona, carona)
    return True


def resumo_passageiros(carona):
    """Lista de passageiros da carona COM NOME: [{'nome','trecho','trechos','id_reserva'}]."""
    rota = carona.get("rota", [])
    ordem = {f"{rota[i]} -> {rota[i + 1]}": i for i in range(len(rota) - 1)}
    agrupados = {}
    for nome_trecho, lista in carona.get("passageiros_por_trecho", {}).items():
        for p in lista:
            chave = (p.get("email_hash"), p.get("id_reserva"))
            g = agrupados.setdefault(chave, {"nome": p.get("nome", "?"), "id_reserva": p.get("id_reserva"), "trechos": []})
            g["trechos"].append(nome_trecho)
    resultado = []
    for g in agrupados.values():
        g["trechos"].sort(key=lambda t: ordem.get(t, 0))
        origem = g["trechos"][0].split(" -> ")[0]
        destino = g["trechos"][-1].split(" -> ")[1]
        g["trecho"] = f"{origem} até {destino}"
        resultado.append(g)
    return resultado


def remover_passageiro(carona, email_hash, id_reserva=None):
    """Tira o passageiro da carona (em memória) e devolve +1 vaga por trecho. Retorna quantos trechos mexeu."""
    mexidos = 0
    vagas = carona.setdefault("vagas_por_trecho", {})
    for nome_trecho, lista in carona.get("passageiros_por_trecho", {}).items():
        def e_dele(p):
            if p.get("email_hash") != email_hash:
                return False
            if id_reserva is not None and p.get("id_reserva") is not None:
                return p.get("id_reserva") == id_reserva
            return True
        nova = [p for p in lista if not e_dele(p)]
        removidos = len(lista) - len(nova)
        if removidos:
            carona["passageiros_por_trecho"][nome_trecho] = nova
            vagas[nome_trecho] = vagas.get(nome_trecho, 0) + removidos
            mexidos += 1
    return mexidos


# ------------------------------------------------------------ migração (1x)
def migrar_global_legado():
    """Se ainda existir o antigo caronas_ativas.json global, quebra em um arquivo por carona."""
    legado = os.path.join(DIRETORIO_ATUAL, "..", "caronas_ativas.json")
    if not os.path.exists(legado):
        return 0
    try:
        with open(legado, "r", encoding="utf-8") as f:
            antigas = json.load(f)
    except (json.JSONDecodeError, OSError):
        return 0
    total = 0
    for id_carona, dados in (antigas or {}).items():
        if id_carona_valido(id_carona) and not carona_existe(id_carona):
            salvar_carona(id_carona, dados)
            total += 1
    os.replace(legado, legado + ".migrado")
    return total
