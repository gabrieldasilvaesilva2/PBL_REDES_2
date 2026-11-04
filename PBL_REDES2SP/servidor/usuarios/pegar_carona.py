from p2p.config_rede import SERVIDOR_ID
from p2p import coordenador_2pc, log_2pc
from p2p.coordenador_2pc import executar_reserva
from .gerenciador_de_usuario import (
    adicionar_registro, agora_iso, gerar_hash_email, lock_usuarios,
    ler_usuario, novo_id, salvar_usuario,
)
from .gerenciador_de_viagens import id_carona_valido


def _extrair_pedido(vaga):
  """Lê o que o passageiro escolheu: lista de {id_carona, servidor, origem, destino}."""
  tipo = vaga.get("tipo")
  if tipo == "DIRETA":
    trechos = [(vaga.get("id_carona"), vaga.get("servidor"), vaga.get("trecho_solicitado", ""))]
  elif tipo == "CONEXAO":
    t1, t2 = vaga.get("trecho_1", {}), vaga.get("trecho_2", {})
    trechos = [(t1.get("id_carona"), t1.get("servidor"), t1.get("trecho", "")),
               (t2.get("id_carona"), t2.get("servidor"), t2.get("trecho", ""))]
  else:
    return None, "Erro: Tipo de carona desconhecido."

  pedido = []
  for id_carona, servidor, texto in trechos:
    partes = (texto or "").split(" até ")
    if not id_carona_valido(id_carona) or len(partes) != 2:
      return None, "Erro: Formato de trecho inválido na seleção."
    pedido.append({"id_carona": id_carona, "servidor": servidor or SERVIDOR_ID,
                   "origem": partes[0].strip(), "destino": partes[1].strip()})

  if tipo == "CONEXAO":
    if pedido[0]["id_carona"] == pedido[1]["id_carona"]:
      return None, "Erro: Uma conexão precisa de duas caronas diferentes."
    if pedido[0]["destino"] != pedido[1]["origem"]:
      return None, "Erro: Os trechos da conexão não se encontram na mesma cidade."
  return (tipo, pedido), None


def _montar_registro(tipo, id_reserva, pernas):
  """Registro que vai para o perfil do passageiro, montado com os dados reais das caronas."""
  ids = [p["id_carona"] for p in pernas]
  origem_total = pernas[0]["trecho"].split(" até ")[0]
  destino_total = pernas[-1]["trecho"].split(" até ")[1]
  registro = {
      "id_reserva": id_reserva,
      "tipo": tipo,
      "status": "ativa",
      "ids_caronas": ids,
      "data": pernas[0]["data"],
      "trecho_solicitado": f"{origem_total} até {destino_total}",
      "preco_total": sum(p["preco"] for p in pernas),
      "trechos_viagem": [
          {k: p[k] for k in ("id_carona", "servidor", "motorista", "carro", "cor_carro",
                             "trecho", "horarios", "pontos_parada", "preco")}
          for p in pernas
      ],
      "reservado_em": agora_iso(),
  }
  if tipo == "DIRETA":
    registro["id_carona"] = ids[0]
    registro["motorista"] = pernas[0]["motorista"]
  else:
    registro["motorista"] = " e ".join(p["motorista"] for p in pernas)
    registro["trecho_1"] = registro["trechos_viagem"][0]
    registro["trecho_2"] = registro["trechos_viagem"][1]
  return registro


def _gravar_no_perfil(hash_passageiro, registro):
  """Grava a reserva no perfil do passageiro. Idempotente: se já estiver lá (recuperação), não duplica."""
  with lock_usuarios(("passageiro", hash_passageiro)):
    perfil = ler_usuario("passageiro", hash_passageiro)
    if perfil is None:
      raise RuntimeError("perfil do passageiro não encontrado")
    if any(r.get("id_reserva") == registro["id_reserva"] for r in perfil["historico_corridas"]):
      return
    adicionar_registro(perfil, registro)
    salvar_usuario("passageiro", hash_passageiro, perfil)


def pegar_carona(vaga, email, nome):
  """
  Reserva a vaga em TODOS os trechos (mesmo que as caronas estejam em servidores diferentes) ou em NENHUM.
  Este servidor é o COORDENADOR: roda o 2PC (p2p/coordenador_2pc.py) e, só depois do COMMIT,
  grava a reserva no perfil do passageiro (que mora aqui).
  """
  if not email or not nome:
    return False, "Erro: Dados do usuário incompletos (nome ou identificador ausentes)."
  if not isinstance(vaga, dict):
    return False, "Erro: Seleção de carona inválida."

  try:
    hash_passageiro = gerar_hash_email(email)
    resultado, erro = _extrair_pedido(vaga)
    if erro:
      return False, erro
    tipo, pedido = resultado

    if ler_usuario("passageiro", hash_passageiro) is None:
      return False, "Erro: Arquivo do passageiro não encontrado."

    id_reserva = novo_id()
    passageiro = {"nome": nome, "email_hash": hash_passageiro,
                  "id_reserva": id_reserva, "servidor": SERVIDOR_ID}

    # ---- 2PC: ou todas as caronas confirmam, ou nenhuma é alterada ----
    sucesso, pernas, tx_id = executar_reserva(pedido, passageiro, tipo)
    if not sucesso:
      return False, pernas          # aqui "pernas" é a mensagem de erro

    # ---- Registro no perfil do passageiro (só depois do COMMIT) ----
    try:
      _gravar_no_perfil(hash_passageiro, _montar_registro(tipo, id_reserva, pernas))
    except Exception as e:
      # Não conseguiu gravar o perfil: desfaz as vagas já confirmadas nos servidores
      itens = [{"servidor": p["servidor"], "id_carona": p["id_carona"]} for p in pernas]
      coordenador_2pc.desfazer(tx_id, itens, hash_passageiro, id_reserva)
      coordenador_2pc.concluir(tx_id)
      return False, f"Erro ao registrar a reserva (a reserva foi desfeita): {str(e)}"

    coordenador_2pc.concluir(tx_id)   # tudo concluído: o log do 2PC pode ser apagado
    return True, "Vaga reservada com sucesso em todos os trechos!"

  except Exception as e:
    return False, f"Erro interno ao registrar carona para o passageiro: {str(e)}"


def recuperar_reservas_pendentes():
  """
  Roda ao iniciar o servidor. Se ele caiu no meio de uma reserva depois de decidir COMMIT,
  o log em disco ainda existe: termina o COMMIT (e grava o perfil do passageiro) ou, se algum
  servidor não confirmar, desfaz tudo. Assim nenhuma reserva fica pela metade.
  """
  for nome, log in log_2pc.listar("coord_"):
    if log.get("estado") != "COMMIT":
      log_2pc.apagar(nome)
      continue
    tx_id, passageiro, itens = log["tx_id"], log["passageiro"], log["itens"]
    print(f"[RECUPERAÇÃO] Terminando a reserva {tx_id[:8]} que estava no meio do COMMIT.")
    # tenta por ~10 s: os outros servidores podem estar subindo junto com este
    if coordenador_2pc.reenviar_commit(itens, tx_id, tentativas=10, espera=1):
      try:
        _gravar_no_perfil(passageiro["email_hash"], _montar_registro(log["tipo"], passageiro["id_reserva"], log["pernas"]))
        coordenador_2pc.concluir(tx_id)
        continue
      except Exception as e:
        print(f"[RECUPERAÇÃO] Erro ao gravar o perfil: {e!r}")
    coordenador_2pc.desfazer(tx_id, itens, passageiro["email_hash"], passageiro["id_reserva"])
    coordenador_2pc.concluir(tx_id)
