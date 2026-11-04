# Usa uma imagem oficial do Python limpa e leve
FROM python:3.11-slim

# Define o diretório de trabalho principal dentro do container
WORKDIR /app

# Copia primeiro o arquivo de dependências para aproveitar o cache do Docker
COPY requirements.txt .

# Instala as bibliotecas necessárias (como o networkx) (so pra gerar o grafo a partir da lista de adjacencias e operar nele)
RUN pip install --no-cache-dir -r requirements.txt

# Copia todo o restante do seu projeto (pastas de usuários, JSONs, servidor.py, etc.) para dentro do container
COPY . /app

# Expõe a porta 12345 que é a que eu escolhi pro servidor TCP 
EXPOSE 12345 12346 12347 5001 5002 5003

# ---------------------------------------------------------------------------------------------
# FASE 2 - RODANDO EM DOCKER (comentado: só necessário para rodar em contêineres / outras máquinas)
#
# O mesmo código serve para os 3 servidores; o que muda é o id (BA, MG ou SP), as portas e o rede.json.
#
# 1) Escolher o servidor da imagem (ou passar com -e na hora do docker run):
# ENV SERVIDOR_ID=BA
#
# 2) Dentro de um contêiner "localhost" é o PRÓPRIO contêiner. No rede.json (ou num arquivo apontado
#    pela variável REDE_JSON) troque os endereços, por exemplo:
#      - mesma máquina, rede do Docker:      "http://servidor-mg:5002"
#      - mesma máquina, Docker Desktop:      "http://host.docker.internal:5002"
#      - máquinas diferentes do laboratório: "http://IP_DA_MAQUINA:5002"
#
# 3) Exemplo de execução (um comando por servidor; as portas seguem o rede.json):
#      docker build -t vaijunto-servidor .
#      docker run --name ba -e SERVIDOR_ID=BA -p 12345:12345 -p 5001:5001 -v dados_ba:/app/dados_BA vaijunto-servidor
#      docker run --name mg -e SERVIDOR_ID=MG -p 12346:12346 -p 5002:5002 -v dados_mg:/app/dados_MG vaijunto-servidor
#      docker run --name sp -e SERVIDOR_ID=SP -p 12347:12347 -p 5003:5003 -v dados_sp:/app/dados_SP vaijunto-servidor
#    (o -v guarda os dados e o log do 2PC fora do contêiner: se ele for derrubado e voltar, a recuperação funciona)
#
# 4) Os clientes aceitam host e porta:  python passageiro.py host.docker.internal 12346
# ---------------------------------------------------------------------------------------------

# Comando para iniciar o servidor (o id vem da variável SERVIDOR_ID; padrão BA)
CMD ["python", "servidor.py"]