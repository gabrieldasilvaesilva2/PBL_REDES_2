#  Sistema de Caronas Compartilhadas (PBL - Redes de Computadores)

Aplicação cliente-servidor desenvolvida em **Python** utilizando **Sockets TCP**, estruturada com arquitetura distribuída e containerizada via **Docker**. O sistema permite o cadastro de usuários (passageiros e motoristas), gerenciamento de caronas ativas, validação de rotas utilizando grafos e cancelamento de viagens.
# conexão multi threads ,
 ou seja, cada conexão do usuario gera uma nova threads (pode ser vuneravel em questão de escalabilidade)
 usanodo "import threading" nativo do Python 

Os clientes (motorista e passageiro) rodam em host = "localhost" que só é visível na própria máquina, então é preferível rodar com Docker usando host = "host.docker.internal"  
 ou com o IP do servidor em questão: host = "ip_do_servidor" em outra máquina. 
 port = 12345


#Tecnologias Utilizadas
 **Python 3.11 / 3.13** (Linguagem principal)
* **Sockets TCP** (Comunicação de rede cliente-servidor baseada em JSON)
* **NetworkX** (Biblioteca para manipulação e validação de rotas em grafos baseados em adjacências)
* **Docker / Docker Desktop** (Isolamento e containerização da aplicação)

---
# modo de uso:
 execute o servior.py, ele escutará na porta port = 12345
 agurdando conexão .
 ao executar motorista.py ou  passageiro.py um menu de opções aparecerá 
 para autenticação e comunicação.
 
## Como os dados são guardados (Etapa 2)
* **Perfil do usuário** (`jsons_motoristas/<sha256-do-email>.json` e `jsons_pasageiros/<sha256-do-email>.json`):
  `perfil`, `corridas_ativas` e `historico_corridas`. O histórico guarda **ativas e inativas**: cada registro tem
  `status` (`ativa`, `cancelada`, `cancelada_pelo_motorista`, `cancelada_pelo_passageiro`, ...). Cancelar tira da lista de ativas
  e muda o status no histórico.
* **Viagens** (`usuarios/caronas_ativas/<id_carona>.json`): **um arquivo por carona**, com vagas e passageiros (nome) por trecho.
  Não existe mais JSON global: o lock é por carona, então caronas diferentes nunca esperam uma pela outra.
* **Fonte da verdade da tela**: vagas e passageiros vêm sempre do arquivo da carona; o perfil guarda quais caronas o usuário tem.
  Se o perfil apontar para uma carona que não existe mais, o registro é fechado automaticamente na próxima exibição.
* **Concorrência**: escrita atômica (arquivo temporário + `os.replace`), locks por carona e por usuário, sempre adquiridos na mesma
  ordem (caronas por id, depois usuários) para não haver deadlock. Reserva de conexão = tudo ou nada nas duas caronas.
* **Cascata de cancelamento** feita inteira no servidor, numa só requisição:
  * motorista cancela -> some da carona, do perfil/histórico do motorista e de todos os passageiros (e a vaga é liberada na outra carona de uma conexão);
  * passageiro cancela -> sai do perfil/histórico dele, o nome sai do arquivo da carona e a vaga volta em todos os trechos.
* **Protocolo**: toda mensagem (cliente <-> servidor) vai com 4 bytes de tamanho na frente, para respostas grandes não chegarem cortadas.

## Estrutura do Projeto
```text
PBL/
├── README.md               # Manual de instruções geral do projeto
├── requirements.txt        # Dependências globais (networkx==3.4.2)
│
├── servidor/
│   ├── servidor.py         # Código principal do servidor TCP
│   ├── Dockerfile          # Dockerfile do servidor
│   ├── mapa_adjacencias.json # Base de dados para o servidor gerar o  grafo que verifica existência de cidades/
|   |                           conexões entre elas antes de deixar cadastrar ou buscar carona 
│   └── usuarios/           # Pasta com lógicas, validações e JSONs de usuários gerenciados pelo servidor
│       ├── cadastrar_carona.py      # recebe dados do tipo chave-valor para escrever em arquivo referente a 
|       |                             cadastro de usauario
│       ├── cadastrar_motorista.py   # recebe chave-valor, estrutura o arquivo e para escrita 
|       |                             para o arquivo responsável (formato JSON, nome é a hash do email)
│       ├── cadastro_usuarios.py     # recebe os dados do passageiro, estrutura em chave-valor 
|       |                               para o arquivo responsável (formato JSON, nome é a hash do email)
│       ├── cancelar_viagem.py       # tem chave-valor do id da viagem e o id do dono, que é a hash do email
│       ├── gerenciador_de_viagens.py # (substitui o JSON global) um arquivo por carona + lock por carona
│       ├── gerenciador_de_usuario.py # JSON dos usuários (ativas + histórico), lock por usuário, escrita atômica
│       ├── listar_caronas.py # lista as caronas encontradas para o usuario 
│       ├── login.py # autentica o usuário que tem nome e usuário logado, que é o próprio e-mail atribuído.
│       ├── pegar_carona.py #faz o passageiro se bincular a vaga por trecho
│       ├── validar_cidades.py # valida se a cidade existe com auxilio do grafo 
│       ├── caronas_ativas/  # um JSON por carona (<id_carona>.json)
│       ├── jsons_motoristas/ # pasta onde os jsnos do motorista dicam salvos 
│       └── jsons_passageiros/ #pasta onde o jsom dos motoristas ficam salvos
│
├── passageiro/
│   ├── passageiro.py       # Script interativo do passageiro
│   └── Dockerfile.cliente  # Dockerfile do cliente passageiro
│
└── motorista/
    ├── motorista.py        # Script interativo do motorista
    └── Dockerfile.cliente  # Dockerfile do cliente motorista
