"""
Pequeno "log em disco" do 2PC: um arquivo JSON por item, gravado de forma atômica.
Serve para o servidor se lembrar do que estava fazendo se cair e voltar:

  coord_<tx>.json   COORDENADOR: decisão de COMMIT já tomada (com tudo que precisa para terminar)
  part_<tx>.json    PARTICIPANTE: reserva preparada (voto SIM) ainda sem decisão
  pend_<id>.json    PENDÊNCIAS: operações para outros servidores que ainda precisam dar certo (veja pendencias.py)
"""
import os

from usuarios.gerenciador_de_usuario import PASTA_DADOS, escrever_json_atomico, ler_json

PASTA_LOG = os.path.join(PASTA_DADOS, "log_2pc")
os.makedirs(PASTA_LOG, exist_ok=True)


def _caminho(nome):
    return os.path.join(PASTA_LOG, f"{nome}.json")


def gravar(nome, dados):
    escrever_json_atomico(_caminho(nome), dados)


def ler(nome):
    try:
        return ler_json(_caminho(nome))
    except Exception:
        return None


def apagar(nome):
    try:
        os.remove(_caminho(nome))
    except FileNotFoundError:
        pass


def listar(prefixo):
    """[(nome, dados)] de todos os arquivos que começam com o prefixo."""
    itens = []
    for arquivo in sorted(os.listdir(PASTA_LOG)):
        if arquivo.startswith(prefixo) and arquivo.endswith(".json"):
            nome = arquivo[:-5]
            dados = ler(nome)
            if dados is not None:
                itens.append((nome, dados))
    return itens
