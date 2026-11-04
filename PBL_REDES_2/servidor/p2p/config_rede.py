"""
Configuração da rede de servidores (Fase 2).

Cada servidor é iniciado com o seu id:   python servidor.py BA   (ou MG, SP)
O arquivo rede.json diz onde cada servidor "mora" (URL da API REST P2P e porta dos clientes).
Em outras máquinas / Docker, basta trocar "localhost" pelo IP ou nome do host.
"""
import json
import os

DIRETORIO_SERVIDOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SERVIDOR_ID = os.environ.get("SERVIDOR_ID", "BA").upper()

with open(os.environ.get("REDE_JSON", os.path.join(DIRETORIO_SERVIDOR, "rede.json")), "r", encoding="utf-8") as _f:
    REDE = json.load(_f)

if SERVIDOR_ID not in REDE:
    raise SystemExit(f"Servidor '{SERVIDOR_ID}' não existe no rede.json (opções: {list(REDE)})")

MEU = REDE[SERVIDOR_ID]                                             # minha configuração
PEERS = [sid for sid in REDE if sid != SERVIDOR_ID]                 # os outros servidores

# ---- Tempos (segundos) -------------------------------------------------------
TEMPO_ESPERA_LOCK = 2      # quanto uma transação espera na fila de uma carona ocupada
TIMEOUT_HTTP = 3           # tempo máximo de uma chamada REST a outro servidor
TIMEOUT_PARTICIPANTE = 10  # se o coordenador sumir, o participante se libera sozinho após isso (aborta)
LIMITE_COMMIT = 7          # coordenador só manda COMMIT se a fase 1 acabou antes disso
                           # (menor que TIMEOUT_PARTICIPANTE, para ninguém expirar antes do commit chegar)


def url_do(servidor_id):
    return REDE[servidor_id]["url_p2p"].rstrip("/")
