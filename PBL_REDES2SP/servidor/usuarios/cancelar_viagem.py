"""
Cancelamentos EM CASCATA, agora entre servidores (cada passageiro mora no seu servidor de origem
e uma conexão pode ter caronas em servidores diferentes).

  motorista cancela viagem   -> a carona e o perfil/histórico do motorista são atualizados aqui; depois
                                cada passageiro é avisado (no servidor dele, via REST) para fechar suas reservas
                                e devolver a vaga nas OUTRAS caronas de uma conexão.
  passageiro cancela reserva -> devolve a vaga em TODAS as caronas da reserva (nos servidores donos delas)
                                e só então fecha o registro no perfil/histórico dele.

Nenhum lock é segurado enquanto se chama outro servidor (evita travar a rede inteira).
Todas as operações são idempotentes: se algo falhar no meio, repetir completa o trabalho, e a
autocura de listar_caronas.py fecha reservas de caronas que já não existem.
No histórico o registro NÃO é apagado: ganha status != "ativa" e some das "ativas".
Ordem de locks (quando precisa de dois): carona -> usuário.
"""
from p2p import pendencias
from p2p.cliente_p2p import chamar_peer, liberar_vaga
from p2p.config_rede import SERVIDOR_ID
from .gerenciador_de_usuario import (
    encerrar_registros, gerar_hash_email, lock_usuarios, ler_usuario, salvar_usuario,
)
from .gerenciador_de_viagens import (
    apagar_carona, id_carona_valido, ler_carona, lock_caronas, resumo_passageiros,
)


def servidor_da_carona(registro, id_carona):
  """Em qual servidor mora cada carona de uma reserva (reservas antigas = este servidor)."""
  for perna in registro.get("trechos_viagem", []):
    if perna.get("id_carona") == id_carona and perna.get("servidor"):
      return perna["servidor"]
  return SERVIDOR_ID


def curar_registro_motorista(hash_motorista, id_carona, status="cancelada"):
  """Fecha no perfil do motorista uma viagem cujo arquivo de carona não existe mais."""
  with lock_usuarios(("motorista", hash_motorista)):
    perfil = ler_usuario("motorista", hash_motorista)
    if perfil is None:
      return False
    encerrados = encerrar_registros(perfil, status, id_carona=id_carona)
    if encerrados:
      salvar_usuario("motorista", hash_motorista, perfil)
    return bool(encerrados)


# ------------------------------------------------------------------ motorista
def cancelar_viagem_motorista(hash_motorista, id_carona):
  """Retorna (sucesso, dict_com_resultado | mensagem_de_erro)."""
  if not id_carona_valido(id_carona):
    return False, "Erro: ID da carona não fornecido ou inválido."
  try:
    if ler_usuario("motorista", hash_motorista) is None:
      return False, "Erro: Arquivo do motorista não encontrado."
  except ValueError:
    return False, "Erro: Identificador do motorista inválido."

  # 1) Trava a carona + o motorista, apaga a carona e fecha o registro do motorista
  with lock_caronas([id_carona]), lock_usuarios(("motorista", hash_motorista)):
    carona = ler_carona(id_carona)
    if carona is None:
      # O arquivo já não existe: só falta limpar o perfil (autocura)
      if curar_registro_motorista_sem_lock(hash_motorista, id_carona):
        return True, {"ids_passageiros": [], "id_carona": id_carona, "passageiros_afetados": 0,
                      "mensagem": "A carona já não existia no sistema; o registro foi limpo."}
      return False, "Erro: Carona não encontrada."

    if carona.get("hash_motorista", gerar_hash_email(carona.get("email_motorista", ""))) != hash_motorista:
      return False, "Erro: Esta carona não pertence a você."

    # passageiros (com o servidor onde cada um mora) e os nomes, antes de apagar
    passageiros = {}
    for lista in carona.get("passageiros_por_trecho", {}).values():
      for p in lista:
        passageiros[p.get("email_hash")] = p.get("servidor") or SERVIDOR_ID
    nomes = sorted({p["nome"] for p in resumo_passageiros(carona)})

    apagar_carona(id_carona)        # ponto sem volta
    perfil_m = ler_usuario("motorista", hash_motorista)
    encerrar_registros(perfil_m, "cancelada", id_carona=id_carona,
                       extra={"passageiros_no_cancelamento": nomes})
    salvar_usuario("motorista", hash_motorista, perfil_m)

  # 2) Locks soltos: avisa cada passageiro, no servidor onde ele mora
  afetados, pendentes = [], []
  for hash_p, servidor in passageiros.items():
    if avisar_passageiro(servidor, hash_p, id_carona):
      afetados.append(hash_p)
    else:
      # servidor dele fora do ar: a pendência fica gravada em disco e é repetida até dar certo
      pendencias.registrar({"op": "avisar", "servidor": servidor, "hash_email": hash_p, "id_carona": id_carona})
      pendentes.append(hash_p)

  print(f"Carona {id_carona} removida. Passageiros avisados: {afetados} | pendentes: {pendentes}")
  return True, {"ids_passageiros": afetados + pendentes, "id_carona": id_carona,
                "passageiros_afetados": len(afetados) + len(pendentes),
                "mensagem": "Viagem cancelada e removida de todos os arquivos afetados."
                            + (f" ({len(pendentes)} passageiro(s) em servidor indisponível serão atualizados assim que voltarem.)" if pendentes else "")}


def curar_registro_motorista_sem_lock(hash_motorista, id_carona, status="cancelada"):
  """Versão para quando o lock do motorista já está em mãos."""
  perfil = ler_usuario("motorista", hash_motorista)
  encerrados = encerrar_registros(perfil, status, id_carona=id_carona)
  if encerrados:
    salvar_usuario("motorista", hash_motorista, perfil)
  return bool(encerrados)


def avisar_passageiro(servidor, hash_passageiro, id_carona):
  """Manda o servidor onde o passageiro mora fechar as reservas dessa carona. True se conseguiu."""
  if servidor == SERVIDOR_ID:
    encerrar_reservas_da_carona(hash_passageiro, id_carona)
    return True
  ok, _ = chamar_peer(servidor, "POST", "/passageiros/carona-cancelada",
                      {"hash_email": hash_passageiro, "id_carona": id_carona})
  return ok


def encerrar_reservas_da_carona(hash_passageiro, id_carona):
  """(Servidor de origem do passageiro) A carona foi cancelada: fecha as reservas e libera as outras pernas."""
  with lock_usuarios(("passageiro", hash_passageiro)):
    perfil = ler_usuario("passageiro", hash_passageiro)
    if perfil is None:
      return
    encerrados = encerrar_registros(
        perfil, "cancelada_pelo_motorista", id_carona=id_carona,
        extra={"motivo": "O motorista cancelou a viagem."})
    if encerrados:
      salvar_usuario("passageiro", hash_passageiro, perfil)

  # fora do lock: devolve a vaga nas OUTRAS caronas de uma conexão (podem estar em outros servidores)
  for reg in encerrados:
    for outro in reg.get("ids_caronas", []):
      if outro != id_carona:
        srv = servidor_da_carona(reg, outro)
        if not liberar_vaga(srv, outro, hash_passageiro, reg.get("id_reserva")):
          # servidor da outra carona fora do ar: repete depois até conseguir (a vaga não fica presa)
          pendencias.registrar({"op": "liberar", "servidor": srv, "id_carona": outro,
                                "email_hash": hash_passageiro, "id_reserva": reg.get("id_reserva")})


# ------------------------------------------------------------------ passageiro
def cancelar_reserva_passageiro(hash_passageiro, id_reserva=None, id_carona=None,
                                status="cancelada_pelo_passageiro"):
  """Retorna (sucesso, mensagem). Idempotente: repetir não quebra nada."""
  if not id_reserva and not id_carona:
    return False, "Erro: Informe a reserva (ou a carona) a cancelar."
  try:
    perfil = ler_usuario("passageiro", hash_passageiro)
  except ValueError:
    return False, "Erro: Identificador do passageiro inválido."
  if perfil is None:
    return False, "Erro: Arquivo do passageiro não encontrado."

  def achar(p):
    for reg in p["corridas_ativas"]:
      if id_reserva and reg.get("id_reserva") == id_reserva:
        return reg
      if not id_reserva and id_carona and id_carona in reg.get("ids_caronas", []):
        return reg
    return None

  reg = achar(perfil)
  if reg is None:
    return False, "Erro: Você não está cadastrado como passageiro nesta carona."
  reserva = reg.get("id_reserva")

  # 1) Devolve a vaga em TODAS as caronas da reserva (cada uma no seu servidor).
  #    Se algum servidor estiver fora do ar, para aqui sem mexer no perfil: dá para repetir depois.
  for id_c in reg.get("ids_caronas", []):
    if id_carona_valido(id_c):
      servidor = servidor_da_carona(reg, id_c)
      if not liberar_vaga(servidor, id_c, hash_passageiro, reserva):
        return False, f"Erro: o servidor {servidor} está indisponível. Nada foi alterado; tente novamente."

  # 2) Fecha o registro no perfil/histórico do passageiro
  with lock_usuarios(("passageiro", hash_passageiro)):
    perfil = ler_usuario("passageiro", hash_passageiro)
    encerrar_registros(perfil, status, id_carona=None if reserva else id_carona, id_reserva=reserva)
    salvar_usuario("passageiro", hash_passageiro, perfil)

  return True, "Reserva cancelada com sucesso! A vaga foi liberada em todos os trechos."


def cancelar_viagem(acao, dado):
  """Porta única, sempre devolve (sucesso, resultado)."""
  if acao == "CANCELAR_VIAGEM":
    return cancelar_viagem_motorista(dado.get("hash_email"), dado.get("id_carona"))
  if acao == "CANCELAR_CARONA_PASSAGEIRO":
    return cancelar_reserva_passageiro(dado.get("hash_email"), dado.get("id_reserva"), dado.get("id_carona"))
  return False, f"Erro: Ação '{acao}' não reconhecida."
