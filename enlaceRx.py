#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# Camada Física da Computação
#Carareto
#17/02/2018
#  Camada de Enlace
####################################################

# Importa pacote de tempo
import time

# Threads
import threading

# Class
class RX(object):
  
    def __init__(self, fisica):
        self.fisica      = fisica
        self.buffer      = bytes(bytearray())
        self.threadStop  = False
        self.threadMutex = True
        self.READLEN     = 1024

    def thread(self):
        while not self.threadStop:
            if(self.threadMutex == True):
                try:
                    rxTemp, nRx = self.fisica.read(self.READLEN)
                    if (nRx > 0):
                        self.buffer += rxTemp
                except Exception as erro:
                    # Uma exceção aqui normalmente só acontece em falhas mais
                    # bruscas da porta (não é o caso comum de "fio desconectado",
                    # que apenas para de trazer bytes novos, sem erro). Mesmo
                    # assim, não deixamos a thread morrer: logamos e seguimos
                    # tentando, para que a comunicação se recupere sozinha
                    # quando a porta voltar a responder.
                    print("[RX] aviso: falha ao ler da porta serial ({}); tentando novamente...".format(erro))
                time.sleep(0.01)

    def threadStart(self):       
        self.thread = threading.Thread(target=self.thread, args=())
        self.thread.start()

    def threadKill(self):
        self.threadStop = True

    def threadPause(self):
        self.threadMutex = False

    def threadResume(self):
        self.threadMutex = True

    def getIsEmpty(self):
        if(self.getBufferLen() == 0):
            return(True)
        else:
            return(False)

    def getBufferLen(self):
        return(len(self.buffer))

    def getAllBuffer(self, len):
        self.threadPause()
        b = self.buffer[:]
        self.clearBuffer()
        self.threadResume()
        return(b)

    def getBuffer(self, nData):
        self.threadPause()
        b           = self.buffer[0:nData]
        self.buffer = self.buffer[nData:]
        self.threadResume()
        return(b)

    def peekBuffer(self, nData):
        """ Le os primeiros nData bytes do buffer SEM consumi-los.
        Usado pela camada de protocolo/transporte para tentar montar um
        datagrama completo antes de decidir remover os bytes do buffer. """
        self.threadPause()
        b = self.buffer[0:nData]
        self.threadResume()
        return(b)

    def getNData(self, size):
        while(self.getBufferLen() < size):
            time.sleep(0.05)
        return(self.getBuffer(size))

    def getNDataTimeout(self, size, timeout):
        """ Igual a getNData, mas desiste apos 'timeout' segundos sem que
        o buffer acumule 'size' bytes, retornando None nesse caso. Isso
        permite detectar a "queda do fio"/timeout sem travar a aplicacao. """
        start = time.time()
        while(self.getBufferLen() < size):
            if (time.time() - start) > timeout:
                return(None)
            time.sleep(0.01)
        return(self.getBuffer(size))


    def clearBuffer(self):
        self.buffer = b""


