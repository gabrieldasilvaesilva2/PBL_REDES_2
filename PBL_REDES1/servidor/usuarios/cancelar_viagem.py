"""
Cancelamentos EM CASCATA: tudo acontece dentro do servidor, numa única operação
protegida por locks. O cliente não precisa (nem pode) "completar" a limpeza.

  motorista cancela viagem  -> some do arquivo da carona, do perfil/histórico do
                               motorista e do perfil/histórico de TODOS os passageiros
                               (e as vagas de quem tinha conexão são liberadas na outra carona)
  passageiro cancela reserva -> some do perfil/histórico dele, o nome sai do arquivo
                               da carona e a vaga volta para todos os trechos

No histórico o registro NÃO é apagado: ele passa a ter status != "ativa"
(cancelada_pelo_motorista / cancelada_pelo_passageiro), e some das "ativas".
Ordem de locks: caronas (por id) -> usuários.
"""
from .gerenciador_de_usuario import (
    encerrar_registros, gerar_hash_email, lock_usuarios, ler_usuario, salvar_usuario,
)
from .gerenciador_de_viagens import (
    apagar_carona, id_carona_valido, ler_carona, lock_caronas,
    remover_passageiro, resumo_passageiros, salvar_carona,
)

MAX_TENTATIVAS = 6


def _caronas_ligadas(id_carona, carona):
  """Ids das OUTRAS caronas ligadas por conexão aos passageiros desta carona."""
  ligadas = set()
  for hash_p in {p.get("email_hash") for lista in carona.get("passageiros_por_trecho", {}).values() for p in lista}:
    try:
      perfil = ler_usuario("passageiro", hash_p)
    except ValueError:
      continue
    if not perfil:
      continue
    for reg in perfil["corridas_ativas"]:
      if id_carona in reg.get("ids_caronas", []):
        ligadas.update(reg.get("ids_caronas", []))
  ligadas.discard(id_carona)
  return ligadas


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


def cancelar_viagem_motorista(hash_motorista, id_carona):
  """Retorna (sucesso, dict_com_resultado | mensagem_de_erro)."""
  if not id_carona_valido(id_carona):
    return False, "Erro: ID da carona não fornecido ou inválido."
  try:
    perfil_motorista = ler_usuario("motorista", hash_motorista)
  except ValueError:
    return False, "Erro: Identificador do motorista inválido."
  if perfil_motorista is None:
    return False, "Erro: Arquivo do motorista não encontrado."

  ids_locais = {id_carona}
  for _ in range(MAX_TENTATIVAS):
    carona_previa = ler_carona(id_carona)
    if carona_previa:
      ids_locais |= _caronas_ligadas(id_carona, carona_previa)

    with lock_caronas(ids_locais):
      carona = ler_carona(id_carona)

      if carona is None:
        # O arquivo da carona já não existe: só falta limpar o perfil (autocura)
        if curar_registro_motorista(hash_motorista, id_carona):
          return True, {"ids_passageiros": [], "id_carona": id_carona, "passageiros_afetados": 0,
                        "mensagem": "A carona já não existia no sistema; o registro foi limpo."}
        return False, "Erro: Carona não encontrada."

      if carona.get("hash_motorista", gerar_hash_email(carona.get("email_motorista", ""))) != hash_motorista:
        return False, "Erro: Esta carona não pertence a você."

      ligadas = _caronas_ligadas(id_carona, carona)
      if not ligadas <= ids_locais:
        ids_locais |= ligadas   # apareceu conexão nova: refaz travando também as outras caronas
        continue

      passageiros = {}
      for lista in carona.get("passageiros_por_trecho", {}).values():
        for p in lista:
          passageiros[p.get("email_hash")] = p.get("nome", "?")
      nomes = sorted(set(passageiros.values()))

      with lock_usuarios(("motorista", hash_motorista), *[("passageiro", h) for h in passageiros]):
        # 1) a carona deixa de existir (ponto sem volta: a partir daqui, qualquer
        #    sobra nos perfis é limpa pela autocura na próxima exibição)
        apagar_carona(id_carona)

        # 2) cada passageiro: perfil/histórico + vaga liberada na OUTRA perna da conexão
        afetados = []
        for hash_p in passageiros:
          perfil_p = ler_usuario("passageiro", hash_p)
          if perfil_p is None:
            continue
          encerrados = encerrar_registros(
              perfil_p, "cancelada_pelo_motorista", id_carona=id_carona,
              extra={"motivo": "O motorista cancelou a viagem."})
          for reg in encerrados:
            for outro_id in reg.get("ids_caronas", []):
              if outro_id == id_carona:
                continue
              outra = ler_carona(outro_id)
              if outra and remover_passageiro(outra, hash_p, reg.get("id_reserva")):
                salvar_carona(outro_id, outra)
          salvar_usuario("passageiro", hash_p, perfil_p)
          afetados.append(hash_p)

        # 3) perfil/histórico do motorista
        perfil_m = ler_usuario("motorista", hash_motorista)
        encerrar_registros(perfil_m, "cancelada", id_carona=id_carona,
                           extra={"passageiros_no_cancelamento": nomes})
        salvar_usuario("motorista", hash_motorista, perfil_m)

      print(f"Carona {id_carona} removida. Passageiros afetados: {afetados}")
      return True, {"ids_passageiros": afetados, "id_carona": id_carona,
                    "passageiros_afetados": len(afetados),
                    "mensagem": "Viagem cancelada e removida de todos os arquivos afetados."}

  return False, "Erro: Conflito de concorrência ao cancelar. Tente novamente."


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

  reg_previo = achar(perfil)
  if reg_previo is None:
    return False, "Erro: Você não está cadastrado como passageiro nesta carona."
  ids = [i for i in reg_previo.get("ids_caronas", []) if id_carona_valido(i)]

  with lock_caronas(ids), lock_usuarios(("passageiro", hash_passageiro)):
    perfil = ler_usuario("passageiro", hash_passageiro)
    reg = achar(perfil)
    if reg is None:
      return False, "Erro: Você não está cadastrado como passageiro nesta carona."
    reserva = reg.get("id_reserva")

    # 1) devolve as vagas e tira o nome em TODAS as caronas da reserva
    for id_c in ids:
      carona = ler_carona(id_c)
      if carona and remover_passageiro(carona, hash_passageiro, reserva):
        salvar_carona(id_c, carona)

    # 2) perfil/histórico do passageiro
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
