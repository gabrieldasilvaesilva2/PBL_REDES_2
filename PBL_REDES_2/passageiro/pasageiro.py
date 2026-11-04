import json
import socket
import sys
import hashlib

import struct


# Protocolo: toda mensagem (nos dois sentidos) vai com 4 bytes de tamanho na frente.
class ServidorIndisponivel(Exception):
  """O servidor caiu, perdeu a conexão ou não respondeu a tempo."""


TIMEOUT_RESPOSTA = 40   # segundos esperando resposta (maior que o pior caso de uma reserva entre servidores)


class Conexao:
  """Socket com timeout e reconexão automática: o cliente nunca fica parado esperando um servidor que caiu."""

  def __init__(self, host, port):
    self.host, self.port, self.sock = host, port, None
    self.conectar()

  def conectar(self):
    self.fechar()
    try:
      s = socket.create_connection((self.host, self.port), timeout=5)
    except OSError:
      raise ServidorIndisponivel(f"Servidor {self.host}:{self.port} indisponível no momento. Tente novamente em instantes.")
    s.settimeout(TIMEOUT_RESPOSTA)
    self.sock = s

  def fechar(self):
    if self.sock is not None:
      try:
        self.sock.close()
      except OSError:
        pass
      self.sock = None

  close = fechar


def _receber_exato(sock, n):
  partes = []
  while n > 0:
    pedaco = sock.recv(min(n, 65536))
    if not pedaco:
      return None
    partes.append(pedaco)
    n -= len(pedaco)
  return b"".join(partes)


def enviar(conexao, conteudo):
  texto = conteudo if isinstance(conteudo, str) else json.dumps(conteudo)
  dados = struct.pack(">I", len(texto.encode("utf-8"))) + texto.encode("utf-8")
  if conexao.sock is None:
    conexao.conectar()                  # conexão tinha caído: reconecta sozinho
  try:
    conexao.sock.sendall(dados)
  except OSError:
    conexao.conectar()                  # tenta uma vez em uma conexão nova
    try:
      conexao.sock.sendall(dados)
    except OSError:
      conexao.fechar()
      raise ServidorIndisponivel("Não foi possível enviar o pedido: o servidor está indisponível.")


def receber(conexao):
  try:
    cab = _receber_exato(conexao.sock, 4)
    corpo = None
    if cab is not None:
      (tamanho,) = struct.unpack(">I", cab)
      corpo = _receber_exato(conexao.sock, tamanho)
    if corpo is None:
      raise ConnectionError("conexão encerrada")
    return corpo.decode("utf-8")
  except socket.timeout:
    conexao.fechar()
    raise ServidorIndisponivel(
        f"O servidor não respondeu em {TIMEOUT_RESPOSTA}s. A operação pode ou não ter sido concluída: "
        "confira em 'ver minhas caronas' antes de tentar de novo.")
  except (OSError, struct.error):
    conexao.fechar()
    raise ServidorIndisponivel(
        "O servidor caiu ou a conexão foi perdida. A operação pode ou não ter sido concluída: "
        "confira em 'ver minhas caronas' antes de tentar de novo.")


def fmt_horarios(horarios):
  return " | ".join(f"{c} {h}" for c, h in (horarios or {}).items() if h) or "N/A"


def fmt_pontos(pontos):
  return " | ".join(f"{c}: {p}" for c, p in (pontos or {}).items() if p) or "N/A"


def fmt_preco(valor):
  return f"R$ {valor:.2f}" if isinstance(valor, (int, float)) else "N/A"


def imprimir_pernas(pernas):
  for k, p in enumerate(pernas, 1):
    rotulo = "Trecho" if len(pernas) == 1 else f"Trecho {k}"
    print(f"    - {rotulo}: {p.get('trecho')} [servidor {p.get('servidor', '?')}] | Motorista: {p.get('motorista')} (Carro: {p.get('carro')} - {p.get('cor_carro')})")
    print(f"        Horários: {fmt_horarios(p.get('horarios'))}")
    print(f"        Pontos de parada: {fmt_pontos(p.get('pontos_parada'))}")
    print(f"        Preço do trecho: {fmt_preco(p.get('preco'))}")


def imprimir_oferta(idx, carona):
  """Resultado da busca: DIRETA ou CONEXAO, com todos os dados."""
  print(f"\n[{idx}] Tipo: {carona.get('tipo')}")
  if carona.get("tipo") == "DIRETA":
    print(f"    - ID: {carona.get('id_carona')}")
  else:
    print(f"    - IDs Envolvidos: {carona.get('ids_caronas')}")
    t1, t2 = carona.get("trecho_1", {}), carona.get("trecho_2", {})
    print(f"    - Conexão: chegada {t1.get('chegada_conexao')} -> partida {t2.get('partida_conexao')}")
  imprimir_pernas(carona.get("trechos_viagem", []))
  print(f"    - Data: {carona.get('data')}")
  print(f"    - Vagas disponíveis: {carona.get('vagas_disponiveis', 'N/A')}")
  print(f"    - Preço Total: {fmt_preco(carona.get('preco_total'))}")


def imprimir_reserva(idx, r):
  """Reserva do passageiro (ativa ou do histórico)."""
  print(f"\n[{idx}] {r.get('tipo', 'N/A')} | Status: {r.get('status', 'ativa')}")
  print(f"    - Trecho: {r.get('trecho_solicitado') or r.get('trecho') or 'N/A'}")
  print(f"    - Data: {r.get('data', 'N/A')}")
  if r.get("trechos_viagem"):
    imprimir_pernas(r["trechos_viagem"])
  elif r.get("motorista"):
    print(f"    - Motorista: {r.get('motorista')}")
  print(f"    - Preço Total: {fmt_preco(r.get('preco_total'))}")
  if r.get("motivo"):
    print(f"    - Motivo: {r.get('motivo')}")


def main():
  # Conecta ao servidor na porta 12345
  # Fase 2: escolha o servidor ao abrir:  python motorista.py [host] [porta]  (padrão: localhost 12345 = BA)
  host = sys.argv[1] if len(sys.argv) > 1 else "localhost"
  port = int(sys.argv[2]) if len(sys.argv) > 2 else 12345
  #host = "host.docker.internal"   #com docker local 
  #host = "ip_do_servidor" em outra maquina 

  try:
    client = Conexao(host, port)
  except ServidorIndisponivel as e:
    print(f"ERRO: {e}")
    return

  usuario_logado = None
  nome = None
  while True:
    try:

     # tela de autenticação 
      while usuario_logado is None:
        print("\n=== AUTENTICAÇÃO DE PASSAGEIRO ===")
        print("[1] Login")
        print("[2] Cadastrar")
        print("[0] Sair do Programa")
        resposta_auth = input("Escolha uma opção: ").strip()

        if resposta_auth == "1":
          email = input("Digite seu email: ")
          senha = input("Digite sua senha: ")

          # Envia o login do passageiro como dicionário JSON
          dados_login = {
              "acao": "LOGIN",
              "tipo_usuario": "passageiro",
              "email": email,
              "senha": senha,
          }
          enviar(client, dados_login)
          resposta_servidor = receber(client)
          try:
              resposta_dados = json.loads(resposta_servidor)
              boleano, email_retornado, nome_usuario = resposta_dados
              if boleano:
                  usuario_logado = email
                  nome = nome_usuario
                  print(f"\n[SUCESSO] Login bem-sucedido! Bem-vindo, {nome}!")
                  break  # Quebra o loop de autenticação e libera o menu principal
              else:
                  # Altere aqui para receber os 3 valores (pegando a mensagem no terceiro)
                  _, _, mensagem_erro = resposta_dados
                  print(f"\n[ERRO] {mensagem_erro}")
                
          except (json.JSONDecodeError, IndexError):
              print(f"\n[ERRO] Resposta inesperada do servidor: {resposta_servidor}")

        elif resposta_auth == "2":
          nome_cad = input("Digite seu nome: ")
          email_cad = input("Digite seu email: ")
          senha_cad = input("Digite sua senha: ")

          # Envia o cadastro do passageiro como dicionário JSON
          dados_cadastro = {
              "acao": "cadastro_passageiro",
              "nome": nome_cad,
              "email": email_cad,
              "senha": senha_cad,
          }
          enviar(client, dados_cadastro)

          # Aguarda a resposta do servidor e exibe na tela
          resposta_servidor = receber(client)
          print(f"\nServidor: {resposta_servidor}")

        elif resposta_auth == "0":
          client.close()
          return
        else:
          print("\n[ERRO] Opção inválida. Digite 1, 2 ou 0.")

      # menu do sistema 
      while usuario_logado is not None:
        print(f"\n=== MENU PRINCIPAL (Logado: {nome}) ===")
        print("[1] Procurar e Pegar Carona")
        print("[2] Logout (Trocar de conta)")
        print("[3] cancelar carona")
        print("[4] ver minhas caronas")
        print("[5] ver hiistorico de caronas")
        print("[0] Sair do Sistema")
      
        resposta_menu = input("Escolha uma opção: ").strip()

        if resposta_menu == "1":
          # Loop de validação de cidades de saída e chegada
          while True:
            saida = input("Digite a cidade de saída: ")
            chegada = input("Digite a cidade de chegada: ")

            dados_validacao = {
                "acao": "VALIDAR_CIDADE_ROTA",
                "rota": [saida, chegada],
            }

            enviar(client, dados_validacao)
            resposta_servidor = receber(client)

            if "sucesso" in resposta_servidor.lower():
              print(f"\n[SUCESSO] {resposta_servidor}")
              break
            else:
              print(f"\n[ERRO] {resposta_servidor}")
              print("Por favor, digite as cidades novamente.\n")

          procurar_carona = {
              "acao": "PROCURAR_CARONA",
              "cidade_chegada": chegada,
              "cidade_saida": saida,
          }
          enviar(client, procurar_carona)
          resposta_bruta = receber(client)
          try:
            sucesso, dados = json.loads(resposta_bruta)
          except json.JSONDecodeError:
            print("\n[ERRO] Resposta inválida recebida do servidor.")
            continue

          if not sucesso:
            print(f"\n[ERRO] {dados}")
          elif not dados:
            print("\n[INFO] Nenhuma carona encontrada para este trecho no momento.")
          else:
            print("\n=== CARONAS ENCONTRADAS ===")
            for idx, carona in enumerate(dados, 1):
              imprimir_oferta(idx, carona)

            caronas_disponiveis = dados
            opcao = input("\nDigite o número da carona desejada (ou 0 para cancelar): ").strip()

            if opcao.isdigit():
                idx_escolhido = int(opcao)

                if idx_escolhido == 0:
                    print("\n[INFO] Operação cancelada.")
                    continue

                if 1 <= idx_escolhido <= len(caronas_disponiveis):
                    carona_selecionada = caronas_disponiveis[idx_escolhido - 1]

                    pegar_vaga = {
                        "acao": "PEGAR_VAGA",
                        "vaga": carona_selecionada,
                        "usuario": usuario_logado,
                        "nome": nome
                    }

                    enviar(client, pegar_vaga)
                    resposta_servidor = receber(client)
                    try:
                      res = json.loads(resposta_servidor)
                      marca = "SUCESSO" if res.get("sucesso") else "ERRO"
                      print(f"\n[{marca}] {res.get('mensagem')}")
                    except json.JSONDecodeError:
                      print(f"\n[SERVIDOR] {resposta_servidor}")
                else:
                    print("\n[ERRO] Número da carona inválido.")
            else:
                print("\n[ERRO] Entrada inválida. Digite apenas números.")

        elif resposta_menu == "2":
          print(f"\n[INFO] Logout realizado. Retornando à tela de login...")
          usuario_logado = None
          nome = None
          break  # Quebra o menu principal e volta para o loop de autenticação


        elif resposta_menu == "3":
          hash_do_usuario_logado = hashlib.sha256(usuario_logado.strip().lower().encode("utf-8")).hexdigest()
          dado = {
              "acao": "RETORNAR_CARONAS_ATIVAS",
              "tipo_usuario": "passageiro",
              "hash_email": hash_do_usuario_logado
          }
          enviar(client, dado)
          resposta_servidor = receber(client)
          try:
              # O servidor empacota como: [sucesso, resultado]
              sucesso, caronas = json.loads(resposta_servidor)

              if not sucesso:
                  print(f"\n[ERRO] {caronas}")
              elif not caronas:
                  print("\n[INFO] Você não possui nenhuma carona ativa no momento.")
              else:
                  print("\n=== SUAS CARONAS ATIVAS ===")
                  for idx, c in enumerate(caronas, 1):
                      imprimir_reserva(idx, c)

                  escolha = input("\nDigite o número da carona que deseja cancelar (ou 0 para voltar): ").strip()

                  if not escolha.isdigit():
                      print("\n[ERRO] Digite apenas um número válido.")
                  elif int(escolha) == 0:
                      print("\n[INFO] Operação cancelada.")
                  elif 1 <= int(escolha) <= len(caronas):
                      carona_selecionada = caronas[int(escolha) - 1]

                      # UMA requisição só: o servidor tira você da(s) carona(s), devolve a vaga
                      # e atualiza seu perfil/histórico, tudo junto (funciona para conexão também).
                      enviar(client, {
                          "acao": "CANCELAR_CARONA_PASSAGEIRO",
                          "id_reserva": carona_selecionada.get("id_reserva"),
                          "id_carona": carona_selecionada.get("id_carona"),
                          "hash_email": hash_do_usuario_logado
                      })
                      resposta_cancel = receber(client)
                      try:
                          res = json.loads(resposta_cancel)
                          marca = "SUCESSO" if res.get("sucesso") else "ERRO"
                          print(f"\n[{marca}] {res.get('mensagem')}")
                      except json.JSONDecodeError:
                          print(f"\n[ERRO] Resposta inesperada do servidor: {resposta_cancel}")
                  else:
                      print("\n[ERRO] Número inválido.")
          except json.JSONDecodeError:
              print(f"\n[ERRO] Resposta inesperada do servidor: {resposta_servidor}")


        elif resposta_menu == "4":
          hash_do_usuario_logado = hashlib.sha256(usuario_logado.strip().lower().encode("utf-8")).hexdigest()
          dado = {
              "acao": "RETORNAR_CARONAS_ATIVAS",
              "tipo_usuario": "passageiro",
              "hash_email": hash_do_usuario_logado
          }

          enviar(client, dado)
          resposta_servidor = receber(client)
          try:
              sucesso, corridas_ativas = json.loads(resposta_servidor)

              if not sucesso:
                  print(f"\n[ERRO] {corridas_ativas}")
              elif not corridas_ativas:
                  print("\n[INFO] Você não possui nenhuma carona ativa no momento.")
              else:
                  print("\n=== SUAS CARONAS ATIVAS ===")
                  for idx, carona in enumerate(corridas_ativas, 1):
                      imprimir_reserva(idx, carona)

          except json.JSONDecodeError:
              print(f"\n[ERRO] Resposta inesperada do servidor: {resposta_servidor}")


        elif resposta_menu == "5":
          hash_do_usuario_logado = hashlib.sha256(usuario_logado.strip().lower().encode("utf-8")).hexdigest()
          dado = {
              "acao": "RETORNAR_HISTORICO_CARONA",
              "tipo_usuario": "passageiro",
              "hash_email": hash_do_usuario_logado
          }

          enviar(client, dado)
          resposta_servidor = receber(client)
          try:
              resposta_json = json.loads(resposta_servidor)
              if resposta_json.get("sucesso"):
                  historico = resposta_json.get("mensagem", [])

                  if not historico:
                      print("\n[INFO] Você não possui corridas no histórico.")
                  else:
                      print("\n=== SEU HISTÓRICO DE CARONAS ===")
                      for idx, c in enumerate(historico, 1):
                          imprimir_reserva(idx, c)
              else:
                  print(f"\n[ERRO] {resposta_json.get('mensagem', 'Erro ao buscar histórico.')}")
          except json.JSONDecodeError:
              print(f"\n[ERRO] Resposta inesperada do servidor: {resposta_servidor}")

        elif resposta_menu == "0":
          client.close()
          return
        else:
          print("\n[ERRO] Opção inválida.")
    except ServidorIndisponivel as e:
      # Servidor caiu / sem resposta: avisa e volta ao menu (continua logado; reconecta na próxima operação)
      print(f"\n[ERRO] {e}")


if __name__ == "__main__":
  main()