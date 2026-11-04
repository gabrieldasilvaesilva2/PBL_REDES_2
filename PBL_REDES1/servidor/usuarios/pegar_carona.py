import copy

from .gerenciador_de_usuario import (
    adicionar_registro, agora_iso, gerar_hash_email, lock_usuarios,
    ler_usuario, novo_id, salvar_usuario,
)
from .gerenciador_de_viagens import (
    id_carona_valido, ler_carona, lock_caronas, resumo_perna, salvar_carona,
)


def _extrair_pedido(vaga):
  """Lê o que o passageiro escolheu: lista de (id_carona, origem, destino)."""
  tipo = vaga.get("tipo")
  if tipo == "DIRETA":
    trechos = [(vaga.get("id_carona"), vaga.get("trecho_solicitado", ""))]
  elif tipo == "CONEXAO":
    t1, t2 = vaga.get("trecho_1", {}), vaga.get("trecho_2", {})
    trechos = [(t1.get("id_carona"), t1.get("trecho", "")), (t2.get("id_carona"), t2.get("trecho", ""))]
  else:
    return None, "Erro: Tipo de carona desconhecido."

  pedido = []
  for id_carona, texto in trechos:
    partes = (texto or "").split(" até ")
    if not id_carona_valido(id_carona) or len(partes) != 2:
      return None, "Erro: Formato de trecho inválido na seleção."
    pedido.append((id_carona, partes[0].strip(), partes[1].strip()))

  if tipo == "CONEXAO":
    if pedido[0][0] == pedido[1][0]:
      return None, "Erro: Uma conexão precisa de duas caronas diferentes."
    if pedido[0][2] != pedido[1][1]:
      return None, "Erro: Os trechos da conexão não se encontram na mesma cidade."
  return (tipo, pedido), None


def pegar_carona(vaga, email, nome):
  """
  Reserva a vaga em TODOS os trechos (ou em nenhum):
    1) trava as caronas envolvidas (ordem fixa) e o passageiro;
    2) revalida vagas com os dados ATUAIS dos arquivos;
    3) grava as caronas e depois o perfil do passageiro (desfaz se algo falhar).
  Os dados que vão para o perfil são montados aqui, a partir dos arquivos das
  caronas, e não confiados ao que o cliente mandou.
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
    ids = [p[0] for p in pedido]

    with lock_caronas(ids), lock_usuarios(("passageiro", hash_passageiro)):
      perfil_passageiro = ler_usuario("passageiro", hash_passageiro)
      if perfil_passageiro is None:
        return False, "Erro: Arquivo do passageiro não encontrado."

      caronas = {}
      for id_carona in ids:
        carona = ler_carona(id_carona)
        if carona is None:
          return False, "Erro: Esta carona não existe mais."
        caronas[id_carona] = carona
      originais = copy.deepcopy(caronas)

      if tipo == "CONEXAO" and caronas[ids[0]].get("data") != caronas[ids[1]].get("data"):
        return False, "Erro: As caronas da conexão não são do mesmo dia."

      # Validação de vagas e de reserva duplicada (sob lock = sem corrida)
      pernas = []
      for ordem, (id_carona, origem, destino) in enumerate(pedido, 1):
        perna, erro = resumo_perna(caronas[id_carona], origem, destino)
        if erro:
          return False, erro
        if perna["vagas_disponiveis"] <= 0:
          sufixo = "" if tipo == "DIRETA" else f" da carona {ordem}"
          return False, f"Erro: O trecho {perna['trecho_lotado']}{sufixo} lotou enquanto você escolhia!"
        for nome_trecho in perna["trechos"]:
          ocupantes = caronas[id_carona]["passageiros_por_trecho"].get(nome_trecho, [])
          if any(p.get("email_hash") == hash_passageiro for p in ocupantes):
            return False, f"Erro: Você já tem uma reserva no trecho {nome_trecho} desta carona."
        pernas.append(perna)

      # Efetivação em memória
      id_reserva = novo_id()
      for perna in pernas:
        carona = caronas[perna["id_carona"]]
        for nome_trecho in perna["trechos"]:
          carona["vagas_por_trecho"][nome_trecho] -= 1
          carona["passageiros_por_trecho"].setdefault(nome_trecho, []).append({
              "nome": nome,
              "email_hash": hash_passageiro,
              "id_reserva": id_reserva,
          })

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
              {k: p[k] for k in ("id_carona", "motorista", "carro", "cor_carro", "trecho", "horarios", "pontos_parada", "preco")}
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

      # Gravação: caronas primeiro, depois o perfil; qualquer falha desfaz tudo
      gravadas = []
      try:
        for id_carona in ids:
          salvar_carona(id_carona, caronas[id_carona])
          gravadas.append(id_carona)
        adicionar_registro(perfil_passageiro, registro)
        salvar_usuario("passageiro", hash_passageiro, perfil_passageiro)
      except Exception as e:
        for id_carona in gravadas:
          try:
            salvar_carona(id_carona, originais[id_carona])
          except Exception:
            pass
        return False, f"Erro ao registrar a reserva (nada foi alterado): {str(e)}"

    return True, "Vaga reservada com sucesso em todos os trechos!"

  except Exception as e:
    return False, f"Erro interno ao registrar carona para o passageiro: {str(e)}"
