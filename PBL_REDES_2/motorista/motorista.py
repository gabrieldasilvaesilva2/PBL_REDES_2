import hashlib
import json
import socket
import sys
import uuid
from datetime import datetime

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


def imprimir_viagem_motorista(idx, c):
  """Mostra TODOS os dados da viagem, inclusive o nome dos passageiros."""
  print(f"\n[{idx}] ID da Carona: {c.get('id_carona', 'N/A')}  (status: {c.get('status', 'ativa')})")
  rota = c.get("rota") or []
  print(f"    - Rota: {' -> '.join(rota) if rota else 'N/A'}")
  print(f"    - Data: {c.get('data', 'N/A')}")
  print(f"    - Horários: {fmt_horarios(c.get('horarios_trechos'))}")
  print(f"    - Pontos de parada: {fmt_pontos(c.get('pontos_parada'))}")
  precos = c.get("precos_trechos") or {}
  vagas = c.get("vagas_por_trecho") or {}
  for trecho in vagas or precos:
    print(f"    - {trecho}: {fmt_preco(precos.get(trecho))} | vagas livres: {vagas.get(trecho, 'N/A')}")
  passageiros = c.get("passageiros")
  if passageiros is None:
    return
  if not passageiros:
    print("    - Passageiros: nenhum até agora")
  else:
    print(f"    - Passageiros ({len(passageiros)}):")
    for p in passageiros:
      print(f"        * {p.get('nome', '?')} ({p.get('trecho', 'N/A')})")


def imprimir_historico_motorista(idx, c):
  rota = c.get("rota") or []
  print(f"[{idx}] ID: {c.get('id_carona', 'N/A')} | Rota: {' -> '.join(rota) if rota else 'N/A'} | Data: {c.get('data', 'N/A')} | Status: {c.get('status', 'N/A')}")
  nomes = c.get("passageiros")
  if nomes is not None:   # viagem ativa: passageiros ao vivo
    print(f"      Passageiros: {', '.join(p.get('nome', '?') for p in nomes) or 'nenhum'}")
  elif c.get("passageiros_no_cancelamento") is not None:
    print(f"      Passageiros no cancelamento: {', '.join(c['passageiros_no_cancelamento']) or 'nenhum'}")


def main():
  #host = "host.docker.internal" com docker 
  #host = "ip_doservidor"
  # Fase 2: escolha o servidor ao abrir:  python motorista.py [host] [porta]  (padrão: localhost 12345 = BA)
  host = sys.argv[1] if len(sys.argv) > 1 else "localhost"
  port = int(sys.argv[2]) if len(sys.argv) > 2 else 12345


  try:
    client = Conexao(host, port)
  except ServidorIndisponivel as e:
    print(f"ERRO: {e}")
    return

  usuario_logado = None
  nome = None
  while True:
    try:

     # lop de autenticação 
      while usuario_logado is None:
        print("\n=== AUTENTICAÇÃO DE MOTORISTA ===")
        print("[1] Login")
        print("[2] Cadastrar")
        print("[0] Sair do Programa")
        resposta_auth = input("Escolha uma opção: ").strip()

        if resposta_auth == "1":
          email = input("Digite seu email: ")
          senha = input("Digite sua senha: ")
        
          # Envia o login do motorista como dicionário JSON
          dados_login = {
              "acao": "LOGIN",
              "tipo_usuario": "motorista",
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
          carro = input("Digite o modelo do carro: ")
          cor_carro = input("Digite a cor do carro: ")

          dados_cadastro = {
              "acao": "CADASTRO_MOTORISTA",
              "nome": nome_cad,
              "email": email_cad,
              "senha": senha_cad,
              "carro": carro,
              "cor_carro": cor_carro,
          }

          mensagem_json = json.dumps(dados_cadastro)
          enviar(client, mensagem_json)

          resposta_servidor = receber(client)
          print(f"\nServidor: {resposta_servidor}")

        elif resposta_auth == "0":
          client.close()
          return
        else:
          print("\n[ERRO] Opção inválida. Digite 1, 2 ou 0.")

      # menu 
      while usuario_logado is not None:
        print(f"\n=== MENU PRINCIPAL (Motorista: {nome}) ===")
        print("[1] Ofertar carona")
        print("[2] Cancelar viagem")
        print("[3] Logout (Trocar de conta)")
        print("[4] Ver viagen ativas ")
        print("[5] Ver historico de viagens")
        print("[0] Sair do Sistema")
      
        resposta_menu = input("Escolha uma opção: ").strip()

        if resposta_menu == "1":
          id_carona = str(uuid.uuid4())

          # LOOP DE VALIDAÇÃO DAS CIDADES E ROTAS PELO GRAFO 
          while True:
            rota = []
            origem = input("Digite a cidade de partida: ")
            destino = input("Digite a cidade de destino: ")
            paradas = input("Deseja fazer paradas? (s/n): ")
            rota.append(origem)

            if paradas.lower() == "s":
              while True:
                parada = input(
                    "Digite o nome da cidade que deseja parar (ou 'fim' para"
                    " encerrar): "
                )
                if parada.lower() == "fim":
                  break
                rota.append(parada)
            rota.append(destino)

            # Envia a rota para o servidor validar
            dados_validacao = {"acao": "VALIDAR_CIDADE_ROTA", "rota": rota}
            enviar(client, dados_validacao)
            resposta_servidor = receber(client)

            if "válida" in resposta_servidor.lower():
              print(f"\n[SUCESSO] {resposta_servidor}")
              break
            else:
              print(f"\n[ERRO] {resposta_servidor}")
              print("Por favor, digite a rota novamente.\n")

          # validação de data e horário
          while True:
            dia = input("Digite a data da carona (ex: 25/12/2026): ")
            try:
              datetime.strptime(f"{dia}", "%d/%m/%Y")
              break
            except ValueError:
              print("Formato de data inválido. Tente novamente.")

          while True:
            try:
              vagas = int(input("Digite o número de vagas disponíveis: "))
              if vagas >= 1:
                break
              print("O número de vagas deve ser no mínimo 1.")
            except ValueError:
              print("Por favor, digite apenas números inteiros válidos.")

          horario_trechos = {}
          pontos_parada = {}
        
          for i, cidade in enumerate(rota):
            ponto = input(f"Digite o ponto de referência/parada em {cidade} (ex: Rua X, Câmara de Vereadores): ")
            pontos_parada[cidade] = ponto

          while True:
            partida = input(f"Digite o horário de partida em {rota[0]} (ex: 14:30): ")
            try:
              datetime.strptime(f"{partida}", "%H:%M")
              horario_trechos[rota[0]] = partida
              break
            except ValueError:
              print("Formato de horário inválido. Tente novamente.")

          for i in range(1, len(rota)):
            cidade_anterior = rota[i - 1]
            cidade_atual = rota[i]

            while True:
              chegada = input(
                  f"Digite o horário de chegada em {cidade_atual} (saindo de"
                  f" {cidade_anterior}) (ex: 16:30): "
              )
              try:
                datetime.strptime(chegada, "%H:%M")
                horario_trechos[cidade_atual] = chegada
                break
              except ValueError:
                print("Formato de horário inválido. Tente novamente.")

          precos_trechos = {}
          for i in range(len(rota) - 1):
            cidade_anterior = rota[i]
            cidade_atual = rota[i + 1]
            nome_trecho = f"{cidade_anterior} -> {cidade_atual}"
          
            while True:
              try:
                preco = float(input(f"Digite o preço para o trecho [{nome_trecho}] (ex: 25.00): R$ "))
                if preco >= 0:
                  precos_trechos[nome_trecho] = preco
                  break
                print("O preço não pode ser negativo.")
              except ValueError:
                print("Por favor, digite um valor numérico válido.")

          viagem = {
              "id_carona": id_carona,
              "rota": rota,
              "horarios_trechos": horario_trechos,
              "pontos_parada": pontos_parada,
              "precos_trechos": precos_trechos,
              "vagas": vagas,
              "motorista": usuario_logado,
              "data": dia,
          }
          print("\nCarona estruturada e validada com sucesso!")
          dados_cadastro_viagem = {
              "acao": "CADASTRAR_VIAGEM",
              "viagem": viagem
          }
          enviar(client, dados_cadastro_viagem)
          resposta_servidor = receber(client)
          print(f"\nServidor: {resposta_servidor}")

        elif resposta_menu == "2":
          hash_email_motorista = hashlib.sha256(usuario_logado.strip().lower().encode("utf-8")).hexdigest()

          dados_consulta = {
              "acao": "RETORNAR_CARONAS_ATIVAS",
              "tipo_usuario": "motorista",
              "hash_email": hash_email_motorista
          }

          enviar(client, dados_consulta)
          resposta_servidor = receber(client)

          try:
            sucesso, caronas = json.loads(resposta_servidor)

            if not sucesso:
              print(f"\n[ERRO] {caronas}")
            elif not caronas:
              print("\n[INFO] Você não possui nenhuma viagem ativa no momento.")
            else:
              print("\n=== SUAS VIAGENS ATIVAS ===")
              for idx, c in enumerate(caronas, 1):
                imprimir_viagem_motorista(idx, c)

              escolha = input("\nDigite o número da viagem que deseja cancelar (ou 0 para voltar): ").strip()

              if not escolha.isdigit():
                print("\n[ERRO] Digite apenas um número válido.")
              elif int(escolha) == 0:
                print("\n[INFO] Operação cancelada.")
              elif 1 <= int(escolha) <= len(caronas):
                id_para_cancelar = caronas[int(escolha) - 1].get("id_carona")
                print(f"\n[INFO] Viagem selecionada com ID: {id_para_cancelar}")

                # UMA requisição só: o servidor cancela a viagem e atualiza o motorista
                # e todos os passageiros afetados (sem etapas a completar aqui no cliente).
                enviar(client, {
                    "acao": "CANCELAR_CARONA",
                    "id_carona": id_para_cancelar,
                    "hash_email": hash_email_motorista
                })
                resposta_cancelamento = receber(client)

                try:
                  res = json.loads(resposta_cancelamento)
                  if res.get("sucesso"):
                    print(f"\n[SUCESSO] Viagem {res.get('id_carona')} cancelada com sucesso!")
                    print(f"[INFO] Passageiros afetados: {res.get('passageiros_afetados', len(res.get('ids_passageiros', [])))}")
                  else:
                    print(f"\n[ERRO] Não foi possível cancelar: {res.get('mensagem', 'Erro desconhecido')}")
                except json.JSONDecodeError:
                  print(f"\n[ERRO] Resposta inesperada do servidor: {resposta_cancelamento}")
              else:
                print("\n[ERRO] Número inválido.")
          except json.JSONDecodeError:
            print(f"\n[ERRO] Resposta inesperada do servidor: {resposta_servidor}")


        elif resposta_menu == "3":
          print(f"\n[INFO] Logout realizado. Retornando à tela de login...")
          usuario_logado = None
          nome = None
          break  # Quebra o menu principal e volta para o loop de autenticação


        elif resposta_menu == "4":
          hash_do_usuario_logado = hashlib.sha256(usuario_logado.strip().lower().encode("utf-8")).hexdigest()
          dado = {
              "acao": "RETORNAR_CARONAS_ATIVAS",
              "tipo_usuario": "motorista",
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
              print("\n=== SUAS VIAGENS ATIVAS ===")
              for idx, carona in enumerate(corridas_ativas, 1):
                imprimir_viagem_motorista(idx, carona)
          except json.JSONDecodeError:
            print(f"\n[ERRO] Resposta inesperada do servidor: {resposta_servidor}")

        elif resposta_menu == "5":
          hash_do_usuario_logado = hashlib.sha256(usuario_logado.strip().lower().encode("utf-8")).hexdigest()
          dado = {
              "acao": "RETORNAR_HISTORICO_CARONA",
              "tipo_usuario": "motorista",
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
                print("\n=== SEU HISTÓRICO DE VIAGENS ===")
                for idx, c in enumerate(historico, 1):
                  imprimir_historico_motorista(idx, c)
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