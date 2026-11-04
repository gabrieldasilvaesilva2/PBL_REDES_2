import hashlib
import os
import json
from .gerenciador_de_usuario import criar_json_exclusivo

# Garante que a pasta 'usuarios' exista 
DIRETORIO_ATUAL = os.path.dirname(os.path.abspath(__file__))# pega o diretorio atual do arquivo
DIRETORIO_USUARIOS = os.path.join(DIRETORIO_ATUAL, "jsons_motoristas") # define o caminho pra pasta jsons dos usuarios
os.makedirs(DIRETORIO_USUARIOS, exist_ok=True)


def gerar_hash_email(email):
  email_limpo = email.strip().lower()
  return hashlib.sha256(email_limpo.encode("utf-8")).hexdigest() #gera a hash do email para ser usado como nome do arquivo
  
def cadastrar_motorista(nome, email, senha,carro,cor_carro):
  nome_arquivo = gerar_hash_email(email)
  caminho_arquivo = os.path.join(DIRETORIO_USUARIOS, f"{nome_arquivo}.json")#monta o caminho do arquivo com a hash do email

  
  if os.path.exists(caminho_arquivo):# ve se ja tem um arquivo com essa hash no directorio
    return False, "ERRO: Este e-mail já está cadastrado."

  # cria o dicionario com os dados basicos do usuario
  dados_usuario = {
    "perfil": {"nome": nome,"email": email,"senha": senha,"carro":carro,"cor_carro":cor_carro},
    "historico_corridas":[],"corridas_ativas":[]
  }

  # Cria e escreve os dados no arquivo JSON exclusivo deste usuário
  # cria o arquivo completo de uma vez e só se ainda não existir (sem corrida entre cadastros/logins)
  if not criar_json_exclusivo(caminho_arquivo, dados_usuario):
    return False, "ERRO: Este e-mail já está cadastrado."

  return True, "SUCESSO: Cadastro realizado!"