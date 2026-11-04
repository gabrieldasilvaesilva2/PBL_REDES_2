"""
PENDÊNCIAS: operações dirigidas a OUTROS servidores que não podem ser perdidas.

Se o outro servidor estiver fora do ar, a operação é guardada em disco e uma thread de fundo
repete até dar certo (inclusive depois de este servidor reiniciar). Todas são idempotentes,
então repetir é seguro. Assim nenhum assento fica preso por causa de uma falha temporária.

  desfazer : aborta a transação 2PC e devolve a vaga (reserva que não pôde ser concluída)
  avisar   : manda o servidor do passageiro fechar as reservas de uma carona cancelada
  liberar  : devolve a vaga de um passageiro numa carona de outro servidor
"""
import threading
import time
import uuid

from . import log_2pc, participante_2pc
from .cliente_p2p import chamar_peer, liberar_vaga
from .config_rede import SERVIDOR_ID

INTERVALO = 2   # segundos entre as tentativas


def registrar(op):
    """Guarda a operação em disco; a thread de fundo cuida de repetir."""
    log_2pc.gravar(f"pend_{uuid.uuid4().hex}", op)


def _abortar(servidor, tx_id):
    if servidor == SERVIDOR_ID:
        return participante_2pc.abort(tx_id)[0]
    ok, _ = chamar_peer(servidor, "POST", "/2pc/abort", {"tx_id": tx_id})
    return ok


def _executar(op):
    """True se a operação foi concluída (e pode sair da lista)."""
    tipo = op["op"]
    if tipo == "desfazer":
        # 1º aborta (uma mensagem de COMMIT atrasada passa a ser recusada), 2º devolve a vaga
        if not _abortar(op["servidor"], op["tx_id"]):
            return False
        return all(liberar_vaga(op["servidor"], i, op["email_hash"], op["id_reserva"]) for i in op["ids"])
    if tipo == "avisar":
        ok, _ = chamar_peer(op["servidor"], "POST", "/passageiros/carona-cancelada",
                            {"hash_email": op["hash_email"], "id_carona": op["id_carona"]})
        return ok
    if tipo == "liberar":
        return liberar_vaga(op["servidor"], op["id_carona"], op["email_hash"], op["id_reserva"])
    return True   # operação desconhecida: descarta


def processar_todas():
    for nome, op in log_2pc.listar("pend_"):
        try:
            if _executar(op):
                log_2pc.apagar(nome)
        except Exception as e:
            print(f"[PENDÊNCIA] erro ao executar {op.get('op')}: {e!r}")


def _loop():
    while True:
        time.sleep(INTERVALO)
        processar_todas()


def iniciar():
    threading.Thread(target=_loop, daemon=True).start()
