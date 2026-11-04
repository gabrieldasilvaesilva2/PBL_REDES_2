from p2p.config_rede import SERVIDOR_ID
from .gerenciador_de_usuario import (
    adicionar_registro, agora_iso, gerar_hash_email, lock_usuarios,
    ler_usuario, novo_id, salvar_usuario,
)
from .gerenciador_de_viagens import (
    apagar_carona, caminho_carona, carona_existe, id_carona_valido,
    lock_caronas, salvar_carona,
)


def cadastrar_carona(viagem):
  try:
    # 1. Identifica o email do motorista logado
    usuario_info = viagem.get("motorista")
    if isinstance(usuario_info, dict):
      email_motorista = usuario_info.get("email")
    else:
      email_motorista = str(usuario_info) if usuario_info else ""

    if not email_motorista:
      return False, "Erro: E-mail do motorista não identificado na sessão."

    hash_email = gerar_hash_email(email_motorista)

    # 2. Valida os dados da viagem
    rota = viagem.get("rota")
    if not isinstance(rota, list) or len(rota) < 2:
      return False, "Erro: A rota precisa ter pelo menos origem e destino."
    if len(set(rota)) != len(rota):
      return False, "Erro: A rota não pode repetir cidades."

    try:
      vagas_iniciais = int(viagem.get("vagas"))
    except (TypeError, ValueError):
      return False, "Erro: Número de vagas inválido."
    if vagas_iniciais < 1:
      return False, "Erro: O número de vagas deve ser no mínimo 1."

    id_carona = viagem.get("id_carona") or novo_id()
    if not id_carona_valido(id_carona):
      return False, "Erro: ID da carona inválido."
    data_viagem = viagem.get("data")

    # 3. Cada carona tem o seu próprio arquivo e o seu próprio lock.
    #    Ordem de locks: carona -> usuário (igual em todo o sistema).
    with lock_caronas([id_carona]), lock_usuarios(("motorista", hash_email)):
      perfil_completo = ler_usuario("motorista", hash_email)
      if perfil_completo is None:
        return (
            False,
            "Erro: Arquivo de cadastro do motorista não encontrado na pasta"
            " jsons_motoristas.",
        )
      if carona_existe(id_carona):
        return False, "Erro: Já existe uma carona com este ID."

      perfil = perfil_completo.get("perfil", {})

      # Estrutura por trecho
      vagas_por_trecho = {}
      passageiros_por_trecho = {}
      for i in range(len(rota) - 1):
        nome_trecho = f"{rota[i]} -> {rota[i + 1]}"
        vagas_por_trecho[nome_trecho] = vagas_iniciais
        passageiros_por_trecho[nome_trecho] = []

      carona_estruturada = {
          "id_carona": id_carona,
          "servidor": SERVIDOR_ID,   # servidor (estado) onde esta carona mora
          "motorista": perfil.get("nome", "Motorista"),
          "email_motorista": email_motorista,
          "hash_motorista": hash_email,
          "carro": perfil.get("carro", "Não informado"),
          "cor_carro": perfil.get("cor_carro", "Não informada"),
          "data": data_viagem,
          "rota": rota,
          "horarios_trechos": viagem.get("horarios_trechos", {}),
          "pontos_parada": viagem.get("pontos_parada", {}),
          "precos_trechos": viagem.get("precos_trechos", {}),
          "vagas_iniciais": vagas_iniciais,
          "vagas_por_trecho": vagas_por_trecho,
          "passageiros_por_trecho": passageiros_por_trecho,
      }

      # Registro que fica no perfil do motorista (ativas + histórico)
      registro = {
          "id_carona": id_carona,
          "ids_caronas": [id_carona],
          "status": "ativa",
          "rota": rota,
          "data": data_viagem,
          "horarios_trechos": carona_estruturada["horarios_trechos"],
          "pontos_parada": carona_estruturada["pontos_parada"],
          "precos_trechos": carona_estruturada["precos_trechos"],
          "vagas_iniciais": vagas_iniciais,
          "criada_em": agora_iso(),
      }

      # Grava a carona; se o perfil falhar, desfaz (nada fica pela metade)
      salvar_carona(id_carona, carona_estruturada)
      try:
        adicionar_registro(perfil_completo, registro)
        salvar_usuario("motorista", hash_email, perfil_completo)
      except Exception as e:
        apagar_carona(id_carona)
        return False, f"Erro ao atualizar o arquivo do motorista: {str(e)}"

    return True, "Carona cadastrada com sucesso!"

  except Exception as e:
    return False, f"Erro ao processar o cadastro da carona: {str(e)}"
