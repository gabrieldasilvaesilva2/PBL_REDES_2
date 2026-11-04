"""
API REST P2P: a "porta" por onde os servidores conversam entre si (cada servidor é cliente E servidor).
Os clientes (motorista/passageiro) continuam falando com o servidor por SOCKET, igual no projeto 1.

  POST /2pc/preparar     fase 1 do 2PC (participante vota)
  POST /2pc/commit       fase 2: grava
  POST /2pc/abort        fase 2: descarta
  GET  /2pc/decisao/<tx>  participante pergunta ao coordenador o que foi decidido (timeout/recuperação)
  GET  /caronas          caronas ativas deste servidor (usado na busca)
  GET  /caronas/<id>/existe
  POST /caronas/liberar  tira um passageiro de uma carona e devolve a vaga
  POST /passageiros/carona-cancelada   motorista cancelou: fecha as reservas do passageiro (servidor de origem dele)
  GET  /status           id do servidor e valor do relógio lógico (para depuração)

Toda a concorrência é tratada pelo 2PC + fechaduras + relógio lógico, não pela API.
"""
import logging

from flask import Flask, jsonify, request

from usuarios import cancelar_viagem as cancelamentos
from usuarios.gerenciador_de_viagens import carona_existe, liberar_vaga_local, listar_caronas_ativas
from . import coordenador_2pc, participante_2pc
from .config_rede import MEU, SERVIDOR_ID
from .relogio_logico import relogio

app = Flask(__name__)
logging.getLogger("werkzeug").setLevel(logging.ERROR)   # menos barulho no terminal


@app.before_request
def sincronizar_relogio():
    """Todo pedido de outro servidor traz o relógio dele: incorpora ao nosso."""
    corpo = request.get_json(silent=True) or {}
    recebido = corpo.get("relogio", request.args.get("relogio"))
    if recebido is not None:
        relogio.atualizar(recebido)


def responder(dados, status=200):
    dados["relogio"] = relogio.valor()   # devolve o relógio junto da resposta
    return jsonify(dados), status


@app.post("/2pc/preparar")
def rota_preparar():
    c = request.get_json()
    return responder(participante_2pc.preparar(c["tx_id"], c["ts"], c["coordenador"], c))


@app.post("/2pc/commit")
def rota_commit():
    c = request.get_json()
    ok, msg = participante_2pc.commit(c["tx_id"], c.get("ids_caronas", []))
    return responder({"ok": ok, "mensagem": msg})


@app.post("/2pc/abort")
def rota_abort():
    ok, msg = participante_2pc.abort(request.get_json()["tx_id"])
    return responder({"ok": ok, "mensagem": msg})


@app.get("/2pc/decisao/<tx_id>")
def rota_decisao(tx_id):
    # Participante sem resposta pergunta ao coordenador: COMMIT | ABORT | EM_ANDAMENTO
    return responder({"decisao": coordenador_2pc.decisao(tx_id)})


@app.get("/caronas")
def rota_listar_caronas():
    return responder({"caronas": listar_caronas_ativas()})


@app.get("/caronas/<id_carona>/existe")
def rota_existe(id_carona):
    return responder({"existe": carona_existe(id_carona)})


@app.post("/caronas/liberar")
def rota_liberar():
    c = request.get_json()
    liberar_vaga_local(c["id_carona"], c["email_hash"], c.get("id_reserva"))
    return responder({"ok": True})


@app.post("/passageiros/carona-cancelada")
def rota_carona_cancelada():
    c = request.get_json()
    cancelamentos.encerrar_reservas_da_carona(c["hash_email"], c["id_carona"])
    return responder({"ok": True})


@app.get("/status")
def rota_status():
    return responder({"servidor": SERVIDOR_ID})


def iniciar_api_p2p():
    porta = int(MEU["url_p2p"].rsplit(":", 1)[1])
    print(f"API REST P2P do servidor {SERVIDOR_ID} na porta {porta}")
    app.run(host="0.0.0.0", port=porta, threaded=True, use_reloader=False)
