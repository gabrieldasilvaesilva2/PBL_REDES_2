"""
PARTICIPANTE do Two-Phase Commit (roda no servidor que é DONO da carona).

  FASE 1  preparar(): trava a carona, confere se a vaga existe e VOTA (SIM/NÃO).
                      A alteração fica só na memória (e no log em disco): o JSON da carona NÃO é escrito ainda.
  FASE 2  commit():   escreve o JSON e destrava.
          abort():    descarta a alteração e destrava (o JSON continua como estava).

  TIMEOUT (coordenador sumiu): passados TIMEOUT_PARTICIPANTE segundos sem decisão, este servidor
          PERGUNTA ao coordenador qual foi a decisão:  COMMIT -> grava;  ABORT, sem resposta -> libera a carona.
          Assim ninguém fica bloqueado para sempre.

  RECUPERAÇÃO: o voto SIM fica salvo em disco (log). Se este servidor cair e voltar, ele recarrega
          as reservas preparadas, trava as caronas de novo e resolve do mesmo jeito (pergunta ao coordenador).
"""
import copy
import threading
import time
from collections import OrderedDict

from usuarios.gerenciador_de_viagens import (
    id_carona_valido, ler_carona, obter_lock_carona, resumo_perna, salvar_carona,
)
from . import log_2pc
from .config_rede import SERVIDOR_ID, TEMPO_ESPERA_LOCK, TIMEOUT_PARTICIPANTE
from .fechadura_prioritaria import nova_prioridade

# tx_id -> {"prazo", "coordenador", "extensoes", "resolvendo", "entradas": [{"id_carona", "nova", "fechadura"}]}
_pendentes = {}
_mutex = threading.Lock()   # protege o dicionário acima (commit, abort e timeout nunca se atropelam)

# Resultado das últimas transações, para o COMMIT/ABORT repetido ser inofensivo (idempotente)
_resultados = OrderedDict()
MAX_RESULTADOS = 5000


def _lembrar(tx_id, resultado):
    _resultados[tx_id] = resultado
    while len(_resultados) > MAX_RESULTADOS:
        _resultados.popitem(last=False)


def _nao(motivo):
    return {"voto": "NAO", "motivo": motivo, "servidor": SERVIDOR_ID}


def _salvar_log(tx_id):
    """Guarda o voto SIM em disco (sem os objetos de lock)."""
    with _mutex:
        tx = _pendentes.get(tx_id)
        if tx is None:
            return
        dados = {"tx_id": tx_id, "coordenador": tx["coordenador"],
                 "entradas": [{"id_carona": e["id_carona"], "nova": e["nova"]} for e in tx["entradas"]]}
    log_2pc.gravar(f"part_{tx_id}", dados)


def preparar(tx_id, ts, coordenador, pedido):
    """
    pedido = {"id_carona", "origem", "destino", "passageiro": {nome, email_hash, id_reserva, servidor}}
    ts / coordenador = prioridade da transação (relógio lógico + id do servidor que a iniciou).
    """
    id_carona = pedido.get("id_carona")
    if not id_carona_valido(id_carona):
        return _nao("ID de carona inválido.")

    # 1) Entra na fila da carona. Em caso de disputa, o menor (relógio, servidor) passa primeiro.
    fechadura = obter_lock_carona(id_carona)
    if not fechadura.adquirir(nova_prioridade(ts, coordenador), TEMPO_ESPERA_LOCK):
        return _nao("Carona ocupada por outra reserva (tempo de espera esgotado).")

    votou_sim = False
    try:
        # 2) Com a carona travada, confere os dados ATUAIS do arquivo
        carona = ler_carona(id_carona)
        if carona is None:
            return _nao("Esta carona não existe mais.")

        perna, erro = resumo_perna(carona, pedido["origem"], pedido["destino"])
        if erro:
            return _nao(erro)
        if perna["vagas_disponiveis"] <= 0:
            return _nao(f"O trecho {perna['trecho_lotado']} lotou.")

        passageiro = pedido["passageiro"]
        for trecho in perna["trechos"]:
            ocupantes = carona["passageiros_por_trecho"].get(trecho, [])
            if any(p.get("email_hash") == passageiro["email_hash"] for p in ocupantes):
                return _nao(f"Você já tem uma reserva no trecho {trecho} desta carona.")

        # 3) Monta a versão nova SÓ NA MEMÓRIA (nada é escrito no JSON da carona na fase 1)
        nova = copy.deepcopy(carona)
        for trecho in perna["trechos"]:
            nova["vagas_por_trecho"][trecho] -= 1
            nova["passageiros_por_trecho"].setdefault(trecho, []).append(dict(passageiro))

        # 4) Guarda a transação pendente (com prazo), salva o voto em disco e vota SIM, carona travada
        with _mutex:
            tx = _pendentes.setdefault(tx_id, {"prazo": time.time() + TIMEOUT_PARTICIPANTE,
                                               "coordenador": coordenador, "extensoes": 0,
                                               "resolvendo": False, "entradas": []})
            tx["entradas"].append({"id_carona": id_carona, "nova": nova, "fechadura": fechadura})
        _salvar_log(tx_id)
        votou_sim = True
        return {"voto": "SIM", "servidor": SERVIDOR_ID, "perna": perna}
    finally:
        if not votou_sim:
            fechadura.liberar()   # votou NÃO (ou deu erro): não segura a carona


def _gravar_e_liberar(tx_id, entradas):
    """Escreve os JSONs das caronas e libera. Retorna (ok, mensagem)."""
    for i, e in enumerate(entradas):
        try:
            salvar_carona(e["id_carona"], e["nova"])
        except Exception as erro:
            _descartar(entradas[i:])            # não deixa nenhuma carona travada
            return False, f"Erro ao gravar a carona: {erro}"
        e["fechadura"].liberar()
    log_2pc.apagar(f"part_{tx_id}")
    _lembrar(tx_id, "COMMITADA")
    return True, "Commit realizado."


def commit(tx_id, ids_caronas):
    """Fase 2: grava os JSONs das caronas preparadas e libera. Retorna (ok, mensagem). Idempotente."""
    with _mutex:
        tx = _pendentes.pop(tx_id, None)       # quem retirar primeiro (commit/abort/timeout) é o dono
        ja_feito = _resultados.get(tx_id)
    entradas = tx["entradas"] if tx else []

    if not tx and ja_feito == "COMMITADA":
        return True, "Commit já realizado."    # mensagem repetida: tudo certo
    if {e["id_carona"] for e in entradas} != set(ids_caronas):
        _descartar(entradas)                    # expirou (timeout/abort) ou está incompleta
        log_2pc.apagar(f"part_{tx_id}")
        _lembrar(tx_id, "ABORTADA")
        return False, "Transação expirada ou desconhecida neste servidor."
    return _gravar_e_liberar(tx_id, entradas)


def abort(tx_id):
    """Descarta a transação (idempotente: pode ser chamado mais de uma vez)."""
    with _mutex:
        tx = _pendentes.pop(tx_id, None)
        if tx is None and _resultados.get(tx_id) == "COMMITADA":
            return True, "Já estava commitada (a vaga é devolvida por 'liberar')."
    _descartar(tx["entradas"] if tx else [])
    log_2pc.apagar(f"part_{tx_id}")
    _lembrar(tx_id, "ABORTADA")
    return True, "Abort realizado."


def _descartar(entradas):
    for e in entradas:
        e["fechadura"].liberar()                # NADA é gravado: o JSON continua igual


# ------------------------------------------------------------------ timeout e recuperação
def _perguntar_ao_coordenador(coordenador, tx_id):
    """'COMMIT', 'ABORT', 'EM_ANDAMENTO' ou None (coordenador não respondeu)."""
    if coordenador == SERVIDOR_ID:
        from .coordenador_2pc import decisao
        return decisao(tx_id)
    from .cliente_p2p import chamar_peer
    ok, dados = chamar_peer(coordenador, "GET", f"/2pc/decisao/{tx_id}")
    return dados.get("decisao") if ok else None


def _resolver_vencida(tx_id, coordenador):
    decisao = _perguntar_ao_coordenador(coordenador, tx_id)
    with _mutex:
        tx = _pendentes.get(tx_id)
        if tx is None:
            return                              # um COMMIT/ABORT chegou enquanto perguntávamos
        if decisao == "EM_ANDAMENTO" and tx["extensoes"] < 3:
            tx["extensoes"] += 1                # coordenador ainda decidindo: espera mais um pouco
            tx["prazo"] = time.time() + 5
            tx["resolvendo"] = False
            return
        _pendentes.pop(tx_id)
    if decisao == "COMMIT":
        print(f"[2PC] Timeout: coordenador decidiu COMMIT, gravando a reserva {tx_id[:8]}.")
        _gravar_e_liberar(tx_id, tx["entradas"])
    else:
        print(f"[2PC] Timeout: sem COMMIT do coordenador, carona liberada (reserva {tx_id[:8]}).")
        _descartar(tx["entradas"])
        log_2pc.apagar(f"part_{tx_id}")
        _lembrar(tx_id, "ABORTADA")


def _vigiar_timeouts():
    """Thread de fundo: resolve transações cujo coordenador sumiu (prazo estourado)."""
    while True:
        time.sleep(0.5)
        agora = time.time()
        with _mutex:
            vencidas = [(t, tx["coordenador"]) for t, tx in _pendentes.items()
                        if tx["prazo"] < agora and not tx["resolvendo"]]
            for t, _ in vencidas:
                _pendentes[t]["resolvendo"] = True
        for tx_id, coordenador in vencidas:
            threading.Thread(target=_resolver_vencida, args=(tx_id, coordenador), daemon=True).start()


def recuperar_do_disco():
    """Ao iniciar: recarrega os votos SIM que ficaram sem decisão e trava as caronas de novo."""
    for nome, dados in log_2pc.listar("part_"):
        entradas = []
        for e in dados.get("entradas", []):
            fechadura = obter_lock_carona(e["id_carona"])
            fechadura.adquirir(nova_prioridade())
            entradas.append({"id_carona": e["id_carona"], "nova": e["nova"], "fechadura": fechadura})
        with _mutex:
            _pendentes[dados["tx_id"]] = {"prazo": time.time() + TIMEOUT_PARTICIPANTE,
                                          "coordenador": dados["coordenador"], "extensoes": 0,
                                          "resolvendo": False, "entradas": entradas}
        print(f"[2PC] Recuperada do disco a reserva preparada {dados['tx_id'][:8]} (aguardando decisão).")


def iniciar_vigia_de_timeout():
    threading.Thread(target=_vigiar_timeouts, daemon=True).start()
