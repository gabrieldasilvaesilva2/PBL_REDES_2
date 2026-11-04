"""
COORDENADOR do Two-Phase Commit: é o servidor que recebeu o pedido do passageiro (não existe coordenador fixo).

  FASE 1 (PREPARE): pergunta a cada servidor dono de uma carona se ele consegue reservar. Todos precisam dizer SIM.
  DECISÃO:          com todos os SIM, grava a decisão COMMIT em DISCO (log) antes de avisar qualquer um.
  FASE 2 (COMMIT):  manda gravar (repetindo se o participante não responder).
                    Se qualquer um disser NÃO / não responder a tempo: ABORT para todos e NADA é escrito em nenhum JSON.

Falhas:
  - Se este servidor cair depois da decisão, ao voltar ele lê o log e termina o COMMIT (ver pegar_carona.py).
  - Participantes que ficarem sem resposta perguntam a este servidor a decisão (rota GET /2pc/decisao/<tx>):
      COMMIT (existe no log) | EM_ANDAMENTO (ainda na fase 1) | ABORT (nenhum registro = nunca decidiu commit).
  - Se o COMMIT não puder ser concluído em todos, a reserva é DESFEITA (pendência durável, repetida até dar certo).

As caronas são preparadas sempre em ordem de id (mesma ordem em todos os servidores),
o que evita que duas transações se travem mutuamente.
"""
import threading
import time
import uuid

from . import log_2pc, participante_2pc, pendencias
from .cliente_p2p import chamar_peer
from .config_rede import LIMITE_COMMIT, REDE, SERVIDOR_ID, TIMEOUT_HTTP
from .relogio_logico import relogio

_em_andamento = set()          # transações que ainda estão na fase 1 (sem decisão)
_mutex = threading.Lock()


def decisao(tx_id):
    """Resposta aos participantes que perguntam 'o que foi decidido?'."""
    log = log_2pc.ler(f"coord_{tx_id}")
    if log and log.get("estado") == "COMMIT":
        return "COMMIT"
    with _mutex:
        if tx_id in _em_andamento:
            return "EM_ANDAMENTO"
    return "ABORT"             # sem registro de commit: esta transação nunca será confirmada


def _falar_com(servidor, acao, corpo):
    """Chama o participante: direto se for este servidor mesmo, senão via REST. None = sem resposta."""
    if servidor == SERVIDOR_ID:
        if acao == "preparar":
            return participante_2pc.preparar(corpo["tx_id"], corpo["ts"], corpo["coordenador"], corpo)
        if acao == "commit":
            ok, msg = participante_2pc.commit(corpo["tx_id"], corpo["ids_caronas"])
        else:
            ok, msg = participante_2pc.abort(corpo["tx_id"])
        return {"ok": ok, "mensagem": msg}
    # O PREPARE pode esperar na fila do outro lado: damos um pouco mais de tempo
    ok, dados = chamar_peer(servidor, "POST", f"/2pc/{acao}", corpo, timeout=TIMEOUT_HTTP + 2)
    return dados if ok else None


def _abortar_todos(servidores, tx_id):
    # Aborta até quem não respondeu o PREPARE: ele pode ter votado SIM e ficado travado
    for srv in servidores:
        _falar_com(srv, "abort", {"tx_id": tx_id})


def _commit_com_retentativas(servidor, tx_id, ids, tentativas=3, espera=0.3):
    """True se o participante confirmou. Recusa explícita (expirou) não adianta repetir."""
    for _ in range(tentativas):
        resp = _falar_com(servidor, "commit", {"tx_id": tx_id, "ids_caronas": ids})
        if resp is not None:
            return bool(resp.get("ok"))
        time.sleep(espera)      # sem resposta: servidor pode estar voltando, tenta de novo
    return False


def _ids_por_servidor(itens):
    por_servidor = {}
    for i in itens:
        por_servidor.setdefault(i["servidor"], []).append(i["id_carona"])
    return por_servidor


def reenviar_commit(itens, tx_id, tentativas=3, espera=0.3):
    """Fase 2 para todos os servidores. True só se TODOS confirmaram."""
    return all(_commit_com_retentativas(srv, tx_id, ids, tentativas, espera)
               for srv, ids in _ids_por_servidor(itens).items())


def desfazer(tx_id, itens, email_hash, id_reserva):
    """Reserva que não pôde ser concluída: aborta e devolve as vagas (repetindo até conseguir)."""
    for srv, ids in _ids_por_servidor(itens).items():
        pendencias.registrar({"op": "desfazer", "servidor": srv, "tx_id": tx_id, "ids": ids,
                              "email_hash": email_hash, "id_reserva": id_reserva})


def concluir(tx_id):
    """Reserva totalmente concluída (inclusive no perfil do passageiro): o log não é mais necessário."""
    log_2pc.apagar(f"coord_{tx_id}")


def executar_reserva(pedido, passageiro, tipo):
    """
    pedido = [{"id_carona", "servidor", "origem", "destino"}, ...]   (uma entrada por carona/trecho)
    passageiro = {"nome", "email_hash", "id_reserva", "servidor"}
    Retorna (True, [resumo de cada perna], tx_id) ou (False, "motivo", tx_id).
    Se der True, quem chamou grava o perfil do passageiro e depois chama concluir(tx_id).
    """
    for p in pedido:
        if p["servidor"] not in REDE:
            return False, f"Erro: servidor '{p['servidor']}' desconhecido.", None

    tx_id = str(uuid.uuid4())
    with _mutex:
        _em_andamento.add(tx_id)
    try:
        inicio = time.time()
        pedido = sorted(pedido, key=lambda p: p["id_carona"])
        # Prioridade da transação: só ticka o relógio se for falar com OUTRO servidor
        ts = relogio.tick() if any(p["servidor"] != SERVIDOR_ID for p in pedido) else relogio.valor()

        # ---------------- FASE 1: PREPARE ----------------
        contatados, pernas = [], []
        for p in pedido:
            if p["servidor"] not in contatados:
                contatados.append(p["servidor"])
            voto = _falar_com(p["servidor"], "preparar", {
                "tx_id": tx_id, "ts": ts, "coordenador": SERVIDOR_ID,
                "id_carona": p["id_carona"], "origem": p["origem"], "destino": p["destino"],
                "passageiro": passageiro,
            })
            if voto is None:
                _abortar_todos(contatados, tx_id)
                return False, f"Erro: o servidor {p['servidor']} não respondeu. Nada foi reservado.", tx_id
            if voto.get("voto") != "SIM":
                _abortar_todos(contatados, tx_id)
                return False, f"Erro: {voto.get('motivo', 'reserva recusada')} Nada foi reservado.", tx_id
            pernas.append(voto["perna"])

        if len({perna["data"] for perna in pernas}) > 1:
            _abortar_todos(contatados, tx_id)
            return False, "Erro: As caronas da conexão não são do mesmo dia.", tx_id

        # Demorou demais: os participantes podem estar perto do timeout, então abortamos
        if time.time() - inicio > LIMITE_COMMIT:
            _abortar_todos(contatados, tx_id)
            return False, "Erro: a confirmação demorou demais. Nada foi reservado.", tx_id

        # ---------------- DECISÃO: COMMIT gravado em disco ANTES de avisar os participantes ----------------
        itens = [{"servidor": p["servidor"], "id_carona": p["id_carona"]} for p in pedido]
        log_2pc.gravar(f"coord_{tx_id}", {"tx_id": tx_id, "estado": "COMMIT", "tipo": tipo,
                                          "passageiro": passageiro, "itens": itens, "pernas": pernas})

        # ---------------- FASE 2: COMMIT ----------------
        if not reenviar_commit(itens, tx_id):
            # Algum servidor não confirmou: desfaz tudo (nenhuma reserva fica pela metade)
            desfazer(tx_id, itens, passageiro["email_hash"], passageiro["id_reserva"])
            concluir(tx_id)
            return False, "Erro: um servidor não confirmou a gravação. A reserva foi desfeita.", tx_id

        return True, pernas, tx_id
    finally:
        with _mutex:
            _em_andamento.discard(tx_id)
