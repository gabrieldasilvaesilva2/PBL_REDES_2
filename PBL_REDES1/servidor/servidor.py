import json
import os
import socket
import struct
import threading
import networkx as nx
from usuarios.gerenciador_de_viagens import migrar_global_legado
from usuarios.pegar_carona import pegar_carona
from usuarios.cadastro_motorista import cadastrar_motorista
from usuarios.cadastro_usuarios import cadastrar_passageiro
from usuarios.login import fazer_login
from usuarios.validar_cidades import validar_rota
from usuarios.cadastrar_carona import cadastrar_carona
from usuarios.listar_caronas import buscar_carona, listar_caronas_ativas_usuario, listar_historico_usuario
from usuarios.cancelar_viagem import cancelar_viagem


# Carrega o dicionario de cidades adjacentes pra converter em grafo e manter em memoria
diretorio_atual = os.path.dirname(os.path.abspath(__file__))
caminho_json = os.path.join(diretorio_atual, "mapa_adjacencias.json")

grafo_bahia = nx.Graph()
try:
  with open(caminho_json, "r", encoding="utf-8") as f:
    dados_adjacencias = json.load(f)
    grafo_bahia = nx.Graph(dados_adjacencias)
    print("grafo de cidades carregado e globalizado com sucesso.")
except FileNotFoundError:
  print("erro no servidor: arquivo 'mapa_adjacencias.json' nao encontrado no diretorio.")



# ---------------------------------------------------------------------------
# Protocolo: cada mensagem (nos dois sentidos) vai com 4 bytes de tamanho na frente.
# Sem isso, JSONs maiores que o buffer do recv() chegavam cortados e quebravam
# a leitura (era a causa de dados "faltando" nas telas).
# ---------------------------------------------------------------------------
TAMANHO_MAXIMO = 10 * 1024 * 1024


def _receber_exato(sock, n):
  partes = []
  while n > 0:
    pedaco = sock.recv(min(n, 65536))
    if not pedaco:
      return None
    partes.append(pedaco)
    n -= len(pedaco)
  return b"".join(partes)


def receber_mensagem(sock):
  cabecalho_msg = _receber_exato(sock, 4)
  if cabecalho_msg is None:
    return None
  (tamanho,) = struct.unpack(">I", cabecalho_msg)
  if tamanho > TAMANHO_MAXIMO:
    return None
  corpo = _receber_exato(sock, tamanho)
  return None if corpo is None else corpo.decode("utf-8")


def enviar_mensagem(sock, texto):
  dados = texto.encode("utf-8")
  sock.sendall(struct.pack(">I", len(dados)) + dados)


def main():
  migrar_global_legado()  # só age se ainda existir o antigo caronas_ativas.json global

  host = ""  # Escuta em todas as interfaces da rede local automaticamente
  port = 12345
  server = socket.socket(socket.AF_INET, socket.SOCK_STREAM) #socket.AF_INET: Define que o servidor utilizará o protocolo IPv4
  server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
  server.bind((host, port))
  server.listen(128)

  print(f"Servidor escutando na porta {port}...")

  while True:
    client_socket, addr = server.accept() #esperando alguém se conectar.
    print(f"Conexão recebida de {addr}")

    client_handler = threading.Thread(
        target=handle_client, args=(client_socket,), daemon=True
    )
    client_handler.start()


def processar_requisicao(requisicao):
  """Recebe o dicionário do cliente e devolve o TEXTO da resposta."""
  acao = requisicao.get("acao")

  if acao == "cadastro_passageiro":
    sucesso, mensagem = cadastrar_passageiro(
        requisicao.get("nome"), requisicao.get("email"), requisicao.get("senha"))
    return mensagem

  if acao == "CADASTRO_MOTORISTA":
    sucesso, mensagem = cadastrar_motorista(
        requisicao.get("nome"), requisicao.get("email"), requisicao.get("senha"),
        requisicao.get("carro"), requisicao.get("cor_carro"))
    return mensagem

  if acao == "LOGIN":
    sucesso, dado1, dado2 = fazer_login(
        requisicao.get("tipo_usuario") or "", requisicao.get("email") or "", requisicao.get("senha"))
    # Mantém os 3 valores consistentes para o cliente não quebrar
    return json.dumps([sucesso, dado1, dado2], ensure_ascii=False)

  if acao == "VALIDAR_CIDADE_ROTA":
    sucesso, mensagem = validar_rota(requisicao.get("rota", []), grafo_bahia)
    return mensagem

  if acao == "CADASTRAR_VIAGEM":
    sucesso, mensagem = cadastrar_carona(requisicao.get("viagem", {}))
    return mensagem

  if acao == "PROCURAR_CARONA":
    sucesso, resultado = buscar_carona(requisicao, grafo_bahia)
    return json.dumps([sucesso, resultado], ensure_ascii=False)

  if acao == "PEGAR_VAGA":
    sucesso, mensagem = pegar_carona(
        requisicao.get("vaga"), requisicao.get("usuario"), requisicao.get("nome"))
    return json.dumps({"sucesso": sucesso, "mensagem": mensagem}, ensure_ascii=False)

  if acao == "RETORNAR_CARONAS_ATIVAS":
    # Já cruza o perfil com os arquivos das caronas (vagas, passageiros com nome, etc.)
    sucesso, resultado = listar_caronas_ativas_usuario(
        requisicao.get("tipo_usuario"), requisicao.get("hash_email"))
    return json.dumps([sucesso, resultado], ensure_ascii=False)

  if acao == "CANCELAR_CARONA":
    # Motorista cancela: a cascata (carona + motorista + TODOS os passageiros) é feita aqui dentro
    sucesso, resultado = cancelar_viagem("CANCELAR_VIAGEM", requisicao)
    if sucesso:
      resposta = {"sucesso": True, **resultado}
    else:
      resposta = {"sucesso": False, "mensagem": resultado, "ids_passageiros": [], "id_carona": requisicao.get("id_carona")}
    return json.dumps(resposta, ensure_ascii=False)

  if acao == "CANCELAR_CARONA_PASSAGEIRO":
    # Passageiro cancela: perfil/histórico dele + arquivo(s) da(s) carona(s), tudo numa operação
    sucesso, resultado = cancelar_viagem("CANCELAR_CARONA_PASSAGEIRO", requisicao)
    return json.dumps({"sucesso": sucesso, "mensagem": resultado}, ensure_ascii=False)

  if acao == "RETORNAR_HISTORICO_CARONA":
    sucesso, resultado = listar_historico_usuario(
        requisicao.get("tipo_usuario"), requisicao.get("hash_email"))
    return json.dumps({"sucesso": sucesso, "mensagem": resultado}, ensure_ascii=False)

  return "ERRO: Ação não reconhecida pelo servidor."


# Função para operações essenciais padronizadas via JSON (dicionário)
def handle_client(client_socket):
  print(f"[CONEXÃO] Atendido pela thread: {threading.current_thread().name}")
  try:
    while True:
      data = receber_mensagem(client_socket)
      if data is None:
        break

      try:
        # Padronizado: lê tudo como um dicionário JSON enviado pelo cliente
        requisicao = json.loads(data)
        if not isinstance(requisicao, dict):
          raise ValueError("a requisição precisa ser um objeto JSON")
      except (json.JSONDecodeError, ValueError):
        enviar_mensagem(client_socket, "ERRO: Formato de dados inválido.")
        continue

      try:
        resposta = processar_requisicao(requisicao)
      except Exception as e:
        # Um erro numa requisição não derruba a thread nem deixa o cliente esperando
        print(f"[ERRO NO SERVIDOR - {requisicao.get('acao')}]: {e!r}")
        resposta = json.dumps([False, f"Erro interno no servidor: {e}"], ensure_ascii=False)
      enviar_mensagem(client_socket, resposta)
  except (ConnectionError, OSError):
    pass
  finally:
    client_socket.close()


if __name__ == "__main__":
  main()
