#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# VERSÃO "MOCK" (falsa) da interfaceFisica.py, usada APENAS para testar o
# servidor e o cliente no MESMO computador, sem Arduino nenhum.
#
# Ela imita exatamente a mesma interface pública da interfaceFisica.py
# real (open/close/write/read/encode/decode), então enlace.py, enlaceRx.py
# e enlaceTx.py funcionam SEM NENHUMA ALTERAÇÃO.
#
# Dois "nomes de porta" fixos representam os dois Arduinos ligados por
# jumper:
#   MOCKCLIENT <-----> MOCKSERVER
#
# NOVO no Projeto 4: simularQuedaDeFio(segundos) - permite demonstrar o
# cenário "--falha fisica" (item 4 do enunciado) sem precisar de hardware:
# durante a janela indicada, os bytes escritos por este lado se PERDEM (não
# chegam ao par), exatamente como aconteceria se o jumper fosse retirado;
# depois da janela, volta a funcionar normalmente sozinho - sem precisar
# reconectar nada manualmente.
#
# NÃO USE ESTE ARQUIVO NA ENTREGA FINAL COM ARDUINO DE VERDADE! Ele só
# existe dentro da pasta teste_sem_hardware/.
#####################################################

import binascii
import queue
import threading
import time

_lock = threading.Lock()
_inboxes = {}  # nome da porta -> queue.Queue() com bytes já codificados (hex)

_PARES = {
    "MOCKCLIENT": "MOCKSERVER",
    "MOCKSERVER": "MOCKCLIENT",
}


def _getInbox(nome):
    with _lock:
        if nome not in _inboxes:
            _inboxes[nome] = queue.Queue()
        return _inboxes[nome]


class fisica(object):
    def __init__(self, name):
        self.name     = name
        self.baudrate = 115200
        self.rxRemain = b""
        self._inbuf   = b""
        self._corteAte = 0.0

    def open(self):
        # garante que as duas "portas" existam
        _getInbox(self.name)
        _getInbox(_PARES[self.name])

    def close(self):
        pass

    def flush(self):
        pass

    def encode(self, data):
        return binascii.hexlify(bytes(data))

    def decode(self, data):
        return binascii.unhexlify(data)

    def simularQuedaDeFio(self, segundos):
        """ Enquanto essa janela de tempo não passar, tudo que este lado
        escrever se perde (simula jumper desconectado). """
        self._corteAte = time.time() + segundos

    def write(self, txBuffer):
        if time.time() < self._corteAte:
            # "fio desconectado": os bytes se perdem, não chegam ao par -
            # mesmo comportamento (do ponto de vista de quem escreve) de
            # escrever numa porta serial cujo cabo foi retirado.
            return len(txBuffer)
        encoded = self.encode(txBuffer)
        destino = _getInbox(_PARES[self.name])
        destino.put(encoded)
        return len(txBuffer)

    def _preencherBuffer(self):
        caixa = _getInbox(self.name)
        try:
            while True:
                pedaco = caixa.get_nowait()
                self._inbuf += pedaco
        except queue.Empty:
            pass

    def read(self, nBytes):
        self._preencherBuffer()
        rxBuffer = self._inbuf[:nBytes]
        self._inbuf = self._inbuf[nBytes:]

        rxBufferConcat = self.rxRemain + rxBuffer
        nValid = (len(rxBufferConcat) // 2) * 2
        rxBufferValid = rxBufferConcat[0:nValid]
        self.rxRemain = rxBufferConcat[nValid:]
        try:
            rxBufferDecoded = self.decode(rxBufferValid)
            nRx = len(rxBuffer)
            return (rxBufferDecoded, nRx)
        except Exception:
            return (b"", 0)
