"""
Cliente da API REST P2P: é assim que um servidor "conversa" com os outros.
Toda chamada para outro servidor incrementa o relógio lógico e leva o valor junto;
a resposta traz o relógio do outro lado, que é incorporado ao nosso.

Detecção de falha: quando um servidor não responde (timeout / recusou conexão) ele é marcado como
INDISPONÍVEL por alguns segundos. Nas buscas ele é pulado na hora, sem esperar o timeout de novo.
"""
import threading
import time

import requests

from .config_rede import PEERS, SERVIDOR_ID, TIMEOUT_HTTP, url_do
from .relogio_logico import relogio

TEMPO_INDISPONIVEL = 5            # segundos que um servidor que falhou fica "de castigo" nas buscas
_indisponiveis = {}               # servidor -> instante até o qual está marcado como indisponível


def chamar_peer(servidor, metodo, caminho, corpo=None, timeout=TIMEOUT_HTTP, pular_se_indisponivel=False):
    """
    Chama a API REST de outro servidor.
    Retorna (True, dict_da_resposta) ou (False, None) se ele estiver fora do ar / demorou.
    """
    if pular_se_indisponivel and _indisponiveis.get(servidor, 0) > time.time():
        return False, None

    corpo = dict(corpo or {})
    corpo["relogio"] = relogio.tick()          # solicitei outro servidor -> relógio anda
    corpo["de_servidor"] = SERVIDOR_ID         # (não usar "origem": no 2PC é a cidade de partida)
    try:
        if metodo == "GET":
            resposta = requests.get(url_do(servidor) + caminho, params={"relogio": corpo["relogio"]}, timeout=timeout)
        else:
            resposta = requests.post(url_do(servidor) + caminho, json=corpo, timeout=timeout)
        dados = resposta.json()
        _indisponiveis.pop(servidor, None)        # respondeu: está vivo
        if "relogio" in dados:
            relogio.atualizar(dados["relogio"])   # recebi resposta -> sincroniza o relógio
        return resposta.ok, dados
    except (requests.RequestException, ValueError):
        _indisponiveis[servidor] = time.time() + TEMPO_INDISPONIVEL
        return False, None


# ---- operações simples usadas pelo resto do sistema ----------------------------------

def listar_caronas_dos_peers():
    """
    Junta as caronas de TODOS os outros servidores, consultando todos AO MESMO TEMPO.
    Servidor fora do ar (ou marcado como indisponível) é simplesmente ignorado.
    """
    todas, mutex = {}, threading.Lock()

    def buscar(peer):
        ok, dados = chamar_peer(peer, "GET", "/caronas", pular_se_indisponivel=True)
        if ok:
            with mutex:
                todas.update(dados.get("caronas", {}))

    threads = [threading.Thread(target=buscar, args=(p,)) for p in PEERS]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return todas


def carona_existe(servidor, id_carona):
    """True / False / None (None = servidor não respondeu: não dá para saber)."""
    ok, dados = chamar_peer(servidor, "GET", f"/caronas/{id_carona}/existe", pular_se_indisponivel=True)
    return dados.get("existe") if ok else None


def liberar_vaga(servidor, id_carona, email_hash, id_reserva):
    """Tira o passageiro da carona no servidor dono dela (local ou remoto). Idempotente."""
    if servidor == SERVIDOR_ID:
        from usuarios.gerenciador_de_viagens import liberar_vaga_local
        return liberar_vaga_local(id_carona, email_hash, id_reserva)
    ok, _ = chamar_peer(servidor, "POST", "/caronas/liberar",
                        {"id_carona": id_carona, "email_hash": email_hash, "id_reserva": id_reserva})
    return ok
