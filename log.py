#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# Camada Física da Computação
# Projeto 4 - Checksum
#
# Módulo de log da transmissão. Gera um arquivo .txt com uma linha para
# CADA pacote enviado ou recebido (tanto no lado cliente quanto no lado
# servidor), conforme pedido no item 3 do enunciado:
#
#   - Instante do envio ou recebimento
#   - É envio ou recebimento
#   - Tipo de mensagem (dados? Ok? Erro?)
#   - Tamanho de bytes total
#   - Pacote enviado (se for pacote do tipo dados)
#   - Total de pacotes (se for pacote do tipo dados)
#   - CRC do payload (se for pacote do tipo dados)
#
# O formato é uma linha por evento, campos separados por " | ", fácil de
# ler tanto por humano quanto por script (ex: pandas.read_csv com sep="|").
####################################################

import os
import time
import threading


class Logger(object):

    CABECALHO = ("instante | direcao | tipo | categoria | bytes_total | "
                 "pacote | total_pacotes | crc_payload | obs")

    def __init__(self, caminho, apelido="", cenario=None):
        pasta = os.path.dirname(caminho)
        if pasta:
            os.makedirs(pasta, exist_ok=True)
        self.caminho = caminho
        self.apelido = apelido
        self._lock = threading.Lock()
        self._arquivo = open(caminho, "a", encoding="utf-8")
        self._escreverCabecalho(cenario)

    # -----------------------------------------------------------
    def _agora(self):
        agora = time.time()
        ms = int((agora - int(agora)) * 1000)
        return time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(agora)) + ".{:03d}".format(ms)

    def _escreverCabecalho(self, cenario):
        linha = "\n==== {} - execução iniciada em {}".format(self.apelido, self._agora())
        if cenario:
            linha += " - cenário: {}".format(cenario)
        linha += " ====\n"
        with self._lock:
            self._arquivo.write(linha)
            self._arquivo.write(self.CABECALHO + "\n")
            self._arquivo.flush()

    # -----------------------------------------------------------
    def registrar(self, direcao, tipoNome, categoria, bytesTotal,
                   pacote="-", totalPacotes="-", crc="-", obs=""):
        linha = "{} | {} | {} | {} | {} | {} | {} | {} | {}\n".format(
            self._agora(), direcao, tipoNome, categoria, bytesTotal,
            pacote, totalPacotes, crc, obs)
        with self._lock:
            self._arquivo.write(linha)
            self._arquivo.flush()

    def separador(self, texto):
        with self._lock:
            self._arquivo.write("---- {} ----\n".format(texto))
            self._arquivo.flush()

    def fechar(self):
        with self._lock:
            try:
                self._arquivo.close()
            except Exception:
                pass


def nomeArquivoLog(pasta, apelido, cenario=None):
    """ Monta um nome de arquivo de log único por execução, já incluindo o
    cenário de falha testado (quando informado), para facilitar achar o
    log certo na hora da correção. """
    agora = time.strftime("%Y%m%d_%H%M%S")
    partes = [apelido]
    if cenario:
        partes.append(cenario)
    partes.append(agora)
    nome = "_".join(partes) + ".txt"
    return os.path.join(pasta, nome)
