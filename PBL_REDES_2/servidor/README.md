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
 
## Fase 2: 3 servidores descentralizados (BA, MG, SP)
Cada servidor tem seus próprios dados (`dados_BA/`, `dados_MG/`, `dados_SP/`, criados sozinhos) e seu mapa de cidades.
Clientes continuam falando com o servidor por **socket**; os servidores falam entre si por **API REST P2P** (Flask).
Não existe servidor central nem API que trate concorrência: ela é resolvida pelo 2PC + timeout + relógio lógico.

**Como rodar** (um terminal por servidor, dentro de `servidor/`):
```
python servidor.py BA     # clientes na 12345, REST na 5001
python servidor.py MG     # clientes na 12346, REST na 5002
python servidor.py SP     # clientes na 12347, REST na 5003
python motorista.py localhost 12346     # cliente conectado ao servidor MG
```
Endereços e portas ficam em `servidor/rede.json` (em outras máquinas, troque `localhost` pelo IP). Dependências: `pip install -r requirements.txt`.

**Arquivos novos (`servidor/p2p/`)**
* `config_rede.py`: lê o `rede.json` e define os tempos de timeout.
* `relogio_logico.py`: relógio de Lamport. Só anda quando um servidor chama outro (pedido de cliente não mexe).
* `fechadura_prioritaria.py`: lock de cada carona com fila ordenada por (relógio lógico, id do servidor). Na corrida pela última vaga, o menor ganha.
* `participante_2pc.py`: lado do dono da carona. PREPARE trava e vota (sem escrever no JSON); COMMIT grava; ABORT descarta; se o coordenador sumir, o timeout aborta e libera sozinho.
* `coordenador_2pc.py`: lado de quem recebeu o pedido do passageiro. Só manda COMMIT se TODOS votarem SIM; senão ABORT e nenhum JSON é alterado.
* `cliente_p2p.py` / `api_rest.py`: chamadas e rotas REST entre servidores.
* `log_2pc.py` / `pendencias.py`: log em disco e operações que precisam ser repetidas até dar certo.

**Fluxos**
* Busca: o servidor soma as caronas dele com as dos outros (`GET /caronas`); servidor fora do ar é ignorado.
* Reserva (direta ou conexão, mesmo com caronas em servidores diferentes): 2PC, tudo ou nada. O perfil do passageiro só é gravado depois do COMMIT.
* Cancelamento: o motorista avisa o servidor de cada passageiro (`POST /passageiros/carona-cancelada`); o passageiro devolve a vaga em cada servidor dono das caronas (`POST /caronas/liberar`). São operações idempotentes; reservas de caronas que já não existem são fechadas na próxima exibição.

**Falhas e recuperação**
* **Log em disco** (`dados_<ID>/log_2pc/`): o coordenador grava `coord_<tx>.json` (decisão COMMIT) ANTES de avisar os participantes; o participante grava `part_<tx>.json` ao votar SIM; operações para outros servidores que falharam ficam em `pend_*.json`.
* **Coordenador cai depois de decidir COMMIT:** ao reiniciar, lê o log, termina o COMMIT e grava a reserva no perfil do passageiro. Se algum servidor não confirmar, a reserva é desfeita em todos.
* **Coordenador cai antes de decidir:** nenhum registro = ABORT. Os participantes perguntam (`GET /2pc/decisao/<tx>`) quando o timeout vence, e liberam a carona.
* **Participante cai com voto SIM:** ao reiniciar recarrega o voto, trava a carona de novo e resolve do mesmo jeito (pergunta ao coordenador; sem resposta = libera).
* **Pendências** (`pendencias.py`): desfazer reserva, avisar cancelamento e devolver vaga são repetidos a cada 2 s até o outro servidor responder, mesmo depois de reiniciar. São idempotentes.
* **Busca:** consulta os servidores em paralelo; quem falha fica marcado como indisponível por 5 s e é pulado.
* **Clientes (socket):** timeout de 40 s. Se o servidor cair ou não responder, o cliente mostra um aviso, volta ao menu (continua logado) e reconecta sozinho na próxima operação. O aviso lembra de conferir em "ver minhas caronas" se a operação chegou a ser concluída.

**API REST entre servidores** (JSON; toda resposta traz `"relogio"` = relógio lógico do servidor que respondeu; toda requisição também envia `"relogio"` e `"de_servidor"`)

| Método e rota | Corpo / parâmetros | Resposta |
|---|---|---|
| `POST /2pc/preparar` | `tx_id, ts, coordenador, id_carona, origem, destino, passageiro{nome,email_hash,id_reserva,servidor}` | `{"voto":"SIM","servidor","perna":{...dados do trecho: motorista, carro, horários, pontos, preço, vagas...}}` ou `{"voto":"NAO","motivo","servidor"}`. Sempre 200: o voto está no corpo |
| `POST /2pc/commit` | `tx_id, ids_caronas[]` | `{"ok":true/false,"mensagem"}`. `false` = transação expirou/desconhecida. Repetir é seguro |
| `POST /2pc/abort` | `tx_id` | `{"ok":true,"mensagem"}`. Repetir é seguro |
| `GET /2pc/decisao/<tx_id>` | - | `{"decisao":"COMMIT"` \| `"ABORT"` \| `"EM_ANDAMENTO"}` (sem registro = ABORT) |
| `GET /caronas` | - | `{"caronas":{id: carona completa}}`: rota, horários, pontos, preços, vagas por trecho e lista de passageiros por trecho (nome, hash do e-mail, servidor de origem), `servidor`, dados do motorista |
| `GET /caronas/<id>/existe` | - | `{"existe":true/false}` |
| `POST /caronas/liberar` | `id_carona, email_hash, id_reserva` | `{"ok":true}`. Tira o passageiro e devolve a vaga em cada trecho; repetir é seguro |
| `POST /passageiros/carona-cancelada` | `hash_email, id_carona` | `{"ok":true}`. Fecha as reservas do passageiro nessa carona e libera as outras caronas da conexão |
| `GET /status` | - | `{"servidor":"BA"}` |

Códigos HTTP: 200 em operações tratadas (o resultado lógico vai no corpo: `voto`, `ok`, `decisao`), 500 em erro interno. Quem chama trata erro de conexão, timeout ou resposta inválida como "servidor indisponível".

**Limitações conhecidas**
* 2PC bloqueia por natureza: entre o voto SIM e a decisão a carona fica travada. O limite é o timeout de 10 s (`TIMEOUT_PARTICIPANTE`), depois o participante pergunta ao coordenador e, sem resposta, libera.
* Se um participante expirar sozinho (coordenador inalcançável) depois de o coordenador ter decidido COMMIT, o COMMIT é recusado e o coordenador desfaz a reserva nos outros servidores (resultado final: nada reservado).
* A busca baixa todas as caronas dos outros servidores (simples, mas cresce com a quantidade) e conexões usam no máximo 2 caronas.
* Para validar rotas entre estados, o `mapa_adjacencias.json` de cada servidor precisa conter as cidades de BA, MG e SP.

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
│       ├── gerenciador_de_viagens.py # (substitui o JSON global ) um arquivo por carona + lock por carona
│       ├── gerenciador_de_usuario.py # JSON dos usuários (ativas + histórico), lock por usuário, escrita atômica
│       ├── listar_caronas.py # lista as caronas encontradas para o usuario 
│       ├── login.py # autentica o usuário que tem nome e usuário logado, que é o próprio e-mail atribuído.
│       ├── pegar_carona.py #faz o passageiro se vincular a vaga por trecho
│       ├── validar_cidades.py # valida se a cidade existe com auxilio do grafo 
│       ├── caronas_ativas/  # um JSON por carona (<id_carona>.json)
│       ├── jsons_motoristas/ # pasta onde os jsnos do motorista ficam salvos 
│       └── jsons_passageiros/ #pasta onde o jsom dos motoristas ficam salvos
│
├── passageiro/
│   ├── passageiro.py       # Script interativo do passageiro
│   └── Dockerfile.cliente  # Dockerfile do cliente passageiro
│
└── motorista/
    ├── motorista.py        # Script interativo do motorista
    └── Dockerfile.cliente  # Dockerfile do cliente motorista
