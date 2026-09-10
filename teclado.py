#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# Camada Física da Computação
# Projeto 3 - leitor de teclado não-bloqueante
#
# Usado pelo cliente durante a transmissão para detectar as teclas de
# pausar / retomar / abortar sem travar o recebimento dos pacotes.
# Funciona em Windows (msvcrt) e em Linux/Mac com terminal interativo
# (termios). Se não houver terminal interativo disponível (por exemplo,
# rodando dentro de um script automatizado/pipe), cai para um modo em que
# basta digitar a letra e apertar Enter.
####################################################

import sys
import time
import threading
import queue

IS_WINDOWS = sys.platform.startswith("win")

if IS_WINDOWS:
    import msvcrt
else:
    try:
        import termios
        import tty
        import select
        _POSIX_TTY_OK = True
    except Exception:
        _POSIX_TTY_OK = False


class LeitorTeclado(object):
    def __init__(self):
        self._fila = queue.Queue()
        self._parar = False
        self._thread = None

    def iniciar(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def parar(self):
        self._parar = True

    def _loop(self):
        if IS_WINDOWS:
            self._loopWindows()
        elif _POSIX_TTY_OK and sys.stdin.isatty():
            self._loopPosix()
        else:
            self._loopFallbackLinha()

    def _loopWindows(self):
        while not self._parar:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                self._fila.put(ch.lower())
            time.sleep(0.05)

    def _loopPosix(self):
        fd = sys.stdin.fileno()
        antigo = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            while not self._parar:
                r, _, _ = select.select([sys.stdin], [], [], 0.1)
                if r:
                    ch = sys.stdin.read(1)
                    self._fila.put(ch.lower())
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, antigo)

    def _loopFallbackLinha(self):
        # sem terminal interativo: le comandos vindo de stdin (arquivo/pipe),
        # uma letra por linha - usado principalmente em testes automatizados
        try:
            for linha in sys.stdin:
                if self._parar:
                    break
                linha = linha.strip()
                if linha:
                    self._fila.put(linha[0].lower())
        except Exception:
            pass

    def getKey(self):
        """ Retorna a próxima tecla pendente (str) ou None se não houver. """
        try:
            return self._fila.get_nowait()
        except queue.Empty:
            return None
