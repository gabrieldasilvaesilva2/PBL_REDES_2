"""
Fechadura (lock) de uma carona com FILA ordenada pelo relógio lógico.

Se duas transações disputam a mesma carona, passa primeiro a de menor prioridade:
    prioridade = (valor do relógio lógico, id do servidor, número de chegada)
É assim que o relógio lógico desempata a "corrida" pela última vaga, igual em todos os servidores.
Funciona como um Lock normal (acquire/release), mas pode ser liberada por outra thread
(necessário: o PREPARE trava e o COMMIT/ABORT, que chega depois, destrava).
"""
import itertools
import threading
import time

from .config_rede import SERVIDOR_ID
from .relogio_logico import relogio

_contador = itertools.count()


def nova_prioridade(ts=None, origem=None):
    """ts = relógio da transação; sem ts usa o relógio atual (operações locais, sem incrementar)."""
    return (relogio.valor() if ts is None else ts, origem or SERVIDOR_ID, next(_contador))


class FechaduraPrioritaria:
    def __init__(self):
        self._cond = threading.Condition()
        self._ocupada = False
        self._fila = []          # prioridades de quem está esperando

    def adquirir(self, prioridade, timeout=None):
        """Espera sua vez na fila. Retorna False se o tempo acabou."""
        fim = None if timeout is None else time.time() + timeout
        with self._cond:
            self._fila.append(prioridade)
            while self._ocupada or min(self._fila) != prioridade:
                restante = None if fim is None else fim - time.time()
                if restante is not None and restante <= 0:
                    self._fila.remove(prioridade)   # desistiu
                    self._cond.notify_all()
                    return False
                self._cond.wait(restante)
            self._fila.remove(prioridade)
            self._ocupada = True
            return True

    def liberar(self):
        with self._cond:
            self._ocupada = False
            self._cond.notify_all()

    # Mesma interface do threading.Lock, usada pelos módulos antigos (lock_caronas)
    def acquire(self):
        self.adquirir(nova_prioridade())

    def release(self):
        self.liberar()
