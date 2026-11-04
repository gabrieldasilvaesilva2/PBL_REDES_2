"""
Relógio lógico de Lamport do servidor.

Regra deste projeto: o relógio SÓ anda quando um servidor conversa com outro.
Pedidos vindos de clientes (motorista/passageiro) nunca mexem nele.

  - tick():       servidor vai SOLICITAR outro -> soma 1 e manda o valor junto
  - atualizar(x): servidor recebeu mensagem de outro -> fica com max(meu, x) + 1

O valor serve para DESEMPATAR corridas: quem tem o menor (relógio, id do servidor) é atendido primeiro.
"""
import threading


class RelogioLogico:
    def __init__(self):
        self._valor = 0
        self._lock = threading.Lock()

    def valor(self):
        with self._lock:
            return self._valor

    def tick(self):
        with self._lock:
            self._valor += 1
            return self._valor

    def atualizar(self, recebido):
        with self._lock:
            self._valor = max(self._valor, int(recebido)) + 1
            return self._valor


relogio = RelogioLogico()   # um único relógio por servidor
