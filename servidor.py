#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# Camada Física da Computação
# Projeto 4 - Aplicação SERVIDOR (checksum)
#
# Reaproveita a aplicação do Projeto 3 (transmissão de arquivos por
# datagramas com handshake, ACK obrigatório, pause/resume/abort e
# recuperação de fio desconectado) e adiciona o que o Projeto 4 pede:
#
#   1) CRC-16 do payload em todo pacote          -> já vinha do Projeto 3
#      (protocolo.py / binascii.crc_hqx), aqui só é reaproveitado.
#   2) Se o CRC não bater na recepção, quem recebeu devolve um pacote
#      avisando o erro e pedindo reenvio; se estiver ok, a resposta segue
#      normalmente (é o próprio DATA_ACK) -> implementado em transporte.py
#      (TYPE_DATA_CRC_ERROR, tratado automaticamente em receber()/
#      enviarConfirmado()).
#   3) Log em .txt de cada pacote enviado/recebido, com instante, direção,
#      tipo, tamanho, pacote/total (quando for DATA) e CRC -> log.py.
#   4) Cenários de falha proposital (--falha), pedidos no item 4 do
#      enunciado, para gerar os 4 tipos de log exigidos:
#        --falha nenhuma  : transmissão normal
#        --falha ordem    : manda o 1º pacote do 1º arquivo com o SEQ
#                            trocado de propósito (fora de ordem)
#        --falha crc      : corrompe o payload do 1º pacote no fio (o CRC
#                            enviado no head continua sendo o do dado
#                            original, então a corrupção é detectada)
#        --falha fisica   : (só faz sentido junto com a interfaceFisica
#                            mock de teste_sem_hardware/) simula um corte
#                            de fio de alguns segundos logo no início da
#                            transmissão
#      Em todos os casos a transmissão deve terminar com sucesso, graças
#      ao mecanismo de retransmissão que já existia desde o Projeto 3.
####################################################

import os
import sys
import time
import struct
import argparse

from enlace import enlace
from transporte import Transporte
from log import Logger, nomeArquivoLog
import protocolo as proto

ARQUIVOS_DIR = "arquivos_servidor"
LOGS_DIR = "logs"
CHUNK = proto.MAX_PAYLOAD

# ---------------------------------------------------------------
# CONFIGURAÇÃO RÁPIDA - edite aqui se você roda o servidor pelo botão
# "Run"/"Debug" da IDE (sem passar nada por linha de comando). São
# usadas só quando NADA é passado na linha de comando - se você rodar
# pelo terminal com argumentos (ex: "python servidor.py COM3 --falha
# crc"), o que vier no terminal tem prioridade sobre estas variáveis.
#
#   FALHA_PADRAO: troque para "ordem", "crc" ou "fisica" para forçar
#                 aquele cenário de erro sempre que rodar sem argumento.
# ---------------------------------------------------------------
PORTA_PADRAO = "COM4"      # porta serial do Arduino do servidor
FALHA_PADRAO = "nenhuma"   # "nenhuma" | "ordem" | "crc" | "fisica"
CENARIO_PADRAO = None      # nome do log; None = usa o mesmo nome de FALHA_PADRAO


def parseArgs():
    p = argparse.ArgumentParser(description="Servidor - Projeto 4 (Checksum)")
    p.add_argument("porta", nargs="?", default=PORTA_PADRAO,
                    help="porta serial do Arduino do servidor (ex: COM4, /dev/ttyACM0). "
                         "No modo de teste sem hardware, use o nome da porta mock (ex: MOCKSERVER).")
    p.add_argument("--falha", choices=["nenhuma", "ordem", "crc", "fisica"], default=FALHA_PADRAO,
                    help="injeta um erro proposital (item 4 do enunciado) para gerar o log do cenário")
    p.add_argument("--cenario", default=CENARIO_PADRAO,
                    help="nome livre para identificar este log (default: igual a --falha)")
    return p.parse_args()


def listarArquivos():
    if not os.path.isdir(ARQUIVOS_DIR):
        os.makedirs(ARQUIVOS_DIR, exist_ok=True)
    nomes = sorted(f for f in os.listdir(ARQUIVOS_DIR)
                    if os.path.isfile(os.path.join(ARQUIVOS_DIR, f)))
    return nomes


def montarTextoLista(nomes):
    linhas = ["{}) {} ({} bytes)".format(i, n, os.path.getsize(os.path.join(ARQUIVOS_DIR, n)))
              for i, n in enumerate(nomes)]
    return "LISTA:" + ";".join(linhas)


class ArquivoTx(object):
    """ Estado de transmissão de um arquivo (lado servidor). """
    def __init__(self, idx, nome):
        self.idx = idx
        self.nome = nome
        caminho = os.path.join(ARQUIVOS_DIR, nome)
        with open(caminho, "rb") as f:
            self.dados = f.read()
        self.tamanho = len(self.dados)
        self.totalPacotes = max(1, (self.tamanho + CHUNK - 1) // CHUNK) if self.tamanho > 0 else 0
        self.proximoSeq = 0
        self.concluido = (self.tamanho == 0)

    def proximoPacote(self):
        inicio = self.proximoSeq * CHUNK
        return self.dados[inicio:inicio + CHUNK]

    def avancar(self):
        self.proximoSeq += 1
        if self.proximoSeq >= self.totalPacotes:
            self.concluido = True


def negociarArquivos(t, nomesDisponiveis):
    """ Conduz o handshake + escolha de arquivos. Retorna a lista de índices
    escolhidos pelo cliente (na ordem em que foram escolhidos). """
    escolhidos = []
    ultimoChooseSeq = None

    print("Aguardando contato do cliente (HELLO)...")
    while True:
        info, payload = t.esperarTipo([proto.TYPE_HELLO, proto.TYPE_LIST_REQ,
                                        proto.TYPE_CHOOSE, proto.TYPE_CHOOSE_MORE])

        if info["type"] == proto.TYPE_HELLO:
            print("<< HELLO recebido do cliente. Respondendo HELLO_ACK.")
            t.enviar(proto.TYPE_HELLO_ACK, proto.CONTROL_FILE_ID, info["seq"], b"Servidor pronto")
            continue

        if info["type"] == proto.TYPE_LIST_REQ:
            print("<< Cliente pediu a lista de arquivos disponíveis.")
            texto = montarTextoLista(nomesDisponiveis)
            t.enviarTexto(proto.TYPE_LIST_RESP, proto.CONTROL_FILE_ID, info["seq"], texto)
            print(">> Lista enviada: {}".format(nomesDisponiveis))
            continue

        if info["type"] == proto.TYPE_CHOOSE:
            idx = info["fileId"]
            novaEscolha = (ultimoChooseSeq != info["seq"])
            valido = 0 <= idx < len(nomesDisponiveis)
            if novaEscolha:
                ultimoChooseSeq = info["seq"]
                if valido and idx not in escolhidos:
                    escolhidos.append(idx)
                    print("<< Cliente escolheu o arquivo {}) {}".format(idx, nomesDisponiveis[idx]))
                elif not valido:
                    print("<< Cliente escolheu índice inválido ({})".format(idx))
            nomes = [nomesDisponiveis[i] for i in escolhidos]
            if valido:
                texto = "arquivo '{}' escolhido. Selecionados: {}. Deseja adicionar outro arquivo?".format(
                    nomesDisponiveis[idx], ", ".join(nomes))
            else:
                texto = "índice inválido. Selecionados até agora: {}. Escolha novamente.".format(", ".join(nomes))
            t.enviarTexto(proto.TYPE_CHOOSE_ACK, proto.CONTROL_FILE_ID, info["seq"], texto)
            continue

        if info["type"] == proto.TYPE_CHOOSE_MORE:
            querMais = (len(payload) > 0 and payload[0] == 1)
            print("<< Cliente respondeu 'deseja adicionar outro arquivo?': {}".format("SIM" if querMais else "NÃO"))
            if querMais or len(escolhidos) < 2:
                texto = montarTextoLista(nomesDisponiveis)
                if (not querMais) and len(escolhidos) < 2:
                    texto = "AVISO:escolha pelo menos 2 arquivos antes de finalizar;" + texto
                t.enviarTexto(proto.TYPE_LIST_RESP, proto.CONTROL_FILE_ID, info["seq"], texto)
                continue
            nomes = [nomesDisponiveis[i] for i in escolhidos]
            texto = "entendido. Vou iniciar a transmissão simultânea dos arquivos escolhidos: {}".format(", ".join(nomes))
            t.enviarTexto(proto.TYPE_START, proto.CONTROL_FILE_ID, info["seq"], texto)
            print(">> Iniciando transmissão simultânea de: {}".format(nomes))
            return escolhidos


def montarInjecaoOrdem(arquivoAlvoIdx):
    """ --falha ordem: manda o 1º pacote (seq 0) do arquivo alvo com o SEQ
    trocado de propósito (seq+1), só na 1a tentativa. O cliente vai
    perceber que o pacote chegou fora de ordem (recebeu seq 1 quando
    esperava seq 0), não vai confirmar, e o servidor - ao não receber o
    ACK do seq 0 - retransmite (agora com o seq CERTO), e a transmissão
    termina com sucesso. """
    def injecao(tipo, fileId, seq, payload):
        if tipo == proto.TYPE_DATA and fileId == arquivoAlvoIdx and seq == 0:
            print("\n[FALHA PROPOSITAL] enviando o 1º pacote do arquivo alvo com SEQ TROCADO "
                  "({} -> {}) para simular erro de ordem...\n".format(seq, seq + 1))
            return (tipo, fileId, seq + 1, payload)
        return (tipo, fileId, seq, payload)
    return injecao


def transmitir(t, arquivos, falha):
    """ arquivos: lista de ArquivoTx. Faz o round-robin com ACK obrigatório,
    tratando pause/resume/abort, e aplica (se pedido) a falha proposital
    do cenário --falha no primeiro pacote do primeiro arquivo. Retorna
    True se terminou com sucesso, False se abortado pelo cliente. """
    ativos = [a for a in arquivos if not a.concluido]
    arquivoAlvo = arquivos[0] if arquivos else None

    injecaoFalha = montarInjecaoOrdem(arquivoAlvo.idx) if (falha == "ordem" and arquivoAlvo) else None

    if falha == "fisica" and hasattr(t.com.fisica, "simularQuedaDeFio"):
        print("\n[FALHA PROPOSITAL] simulando fio desconectado por alguns segundos logo no início "
              "da transmissão (o servidor vai insistir retransmitindo até o fio 'voltar')...\n")
        t.com.fisica.simularQuedaDeFio(4.0)
    elif falha == "fisica":
        print("\n[AVISO] --falha fisica só tem efeito automático com a interfaceFisica mock de "
              "teste_sem_hardware/. Com Arduino de verdade, desconecte e reconecte o fio manualmente "
              "durante a transmissão para demonstrar este cenário.\n")

    def logTimeout(a, tentativa):
        print("   [!] sem ACK do arquivo '{}' pacote {} (tentativa {}) - fio pode estar "
              "desconectado, retransmitindo...".format(a.nome, a.proximoSeq, tentativa))

    def tratarPausa(infoPause):
        """ Confirma o PAUSE e bloqueia aqui até chegar RESUME (retorna True)
        ou ABORT (retorna False). """
        print("<< PAUSE recebido do cliente. Pausando transmissão...")
        t.enviar(proto.TYPE_PAUSE_ACK, proto.CONTROL_FILE_ID, infoPause["seq"], b"")
        while True:
            r = t.esperarTipo([proto.TYPE_RESUME, proto.TYPE_ABORT], timeout=None)
            if r is None:
                continue
            infoR, _ = r
            if infoR["type"] == proto.TYPE_ABORT:
                print("<< ABORT recebido do cliente enquanto pausado.")
                t.enviar(proto.TYPE_ABORT_ACK, proto.CONTROL_FILE_ID, infoR["seq"], b"")
                return False
            print("<< RESUME recebido do cliente. Retomando transmissão...")
            t.enviar(proto.TYPE_RESUME_ACK, proto.CONTROL_FILE_ID, infoR["seq"], b"")
            return True

    i = 0
    while ativos:
        a = ativos[i % len(ativos)]
        payload = a.proximoPacote()

        ehAlvoOrdem = (falha == "ordem" and a is arquivoAlvo and a.proximoSeq == 0)
        ehAlvoCrc = (falha == "crc" and a is arquivoAlvo and a.proximoSeq == 0)

        resultado, info, pl = t.enviarConfirmado(
            proto.TYPE_DATA, a.idx, a.proximoSeq, payload, proto.TYPE_DATA_ACK,
            onTimeout=lambda tent, a=a: logTimeout(a, tent),
            tiposDesviaveis=(proto.TYPE_PAUSE, proto.TYPE_ABORT),
            injecaoFalha=(injecaoFalha if ehAlvoOrdem else None),
            corromperCrcNaPrimeiraTentativa=ehAlvoCrc,
        )

        if resultado == "OK":
            print("   -> pacote {}/{} do arquivo '{}' confirmado pelo cliente".format(
                a.proximoSeq + 1, a.totalPacotes, a.nome))
            a.avancar()
            if a.concluido:
                print(">> Arquivo '{}' totalmente enviado ({} pacotes). Enviando FILE_END...".format(
                    a.nome, a.totalPacotes))
                rEnd, infoEnd, _ = t.enviarConfirmado(
                    proto.TYPE_FILE_END, a.idx, a.totalPacotes,
                    struct.pack(">I", a.totalPacotes), proto.TYPE_FILE_END_ACK,
                    tiposDesviaveis=(proto.TYPE_PAUSE, proto.TYPE_ABORT),
                )
                if rEnd == "DESVIO" and infoEnd["type"] == proto.TYPE_ABORT:
                    print("<< ABORT recebido do cliente durante o fechamento de '{}'.".format(a.nome))
                    t.enviar(proto.TYPE_ABORT_ACK, proto.CONTROL_FILE_ID, infoEnd["seq"], b"")
                    return False
                if rEnd == "DESVIO" and infoEnd["type"] == proto.TYPE_PAUSE:
                    if not tratarPausa(infoEnd):
                        return False
                ativos = [x for x in ativos if not x.concluido]
                i = 0
                continue
            i += 1
            continue

        if resultado == "DESVIO" and info["type"] == proto.TYPE_PAUSE:
            if not tratarPausa(info):
                return False
            continue

        if resultado == "DESVIO" and info["type"] == proto.TYPE_ABORT:
            print("<< ABORT recebido do cliente. Encerrando transmissão.")
            t.enviar(proto.TYPE_ABORT_ACK, proto.CONTROL_FILE_ID, info["seq"], b"")
            return False

    t.enviarConfirmado(proto.TYPE_ALL_DONE, proto.CONTROL_FILE_ID, 0, b"", proto.TYPE_ALL_DONE_ACK)
    return True


def rodarServidor(porta, falha="nenhuma", cenario=None, logsDir=LOGS_DIR):
    """ Roda o servidor por completo (handshake + transmissão) numa porta
    dada. Separado de main() para poder ser chamado tanto pela linha de
    comando quanto pelo harness de testes sem hardware
    (teste_sem_hardware/executar_demo_local.py), passando os parâmetros
    diretamente em vez de por sys.argv. Retorna True/False (sucesso) ou
    None se ocorreu um erro inesperado. """
    cenario = cenario or falha

    print("#" * 60)
    print(" SERVIDOR - Projeto 4 - Checksum (CRC-16) + Log")
    print(" Porta serial: {}".format(porta))
    print(" Cenário de falha: {}".format(falha))
    print("#" * 60)

    caminhoLog = nomeArquivoLog(logsDir, "servidor", cenario)
    logger = Logger(caminhoLog, apelido="SERVIDOR", cenario=cenario)
    print("Log desta execução: {}".format(caminhoLog))

    nomesDisponiveis = listarArquivos()
    if not nomesDisponiveis:
        print("[AVISO] pasta '{}' está vazia - coloque arquivos para oferecer ao cliente.".format(ARQUIVOS_DIR))

    com = enlace(porta)
    t = Transporte(com, apelido="SERVIDOR", timeoutAck=1.5, logger=logger)
    sucesso = None

    try:
        com.enable()
        print("Comunicação aberta. Aguardando cliente...\n")

        escolhidosIdx = negociarArquivos(t, nomesDisponiveis)
        arquivos = [ArquivoTx(idx, nomesDisponiveis[idx]) for idx in escolhidosIdx]

        mapaTotais = {a.idx: a.totalPacotes for a in arquivos}
        t.setTotalPacotesFn(lambda fid: mapaTotais.get(fid))

        print("\n--- Iniciando transmissão simultânea (round-robin) ---")
        sucesso = transmitir(t, arquivos, falha)

        print("\n" + "=" * 60)
        if sucesso:
            print(" RESUMO DA TRANSMISSÃO (SERVIDOR) - concluída com sucesso")
        else:
            print(" RESUMO DA TRANSMISSÃO (SERVIDOR) - abortada pelo cliente")
        print("=" * 60)
        for a in arquivos:
            print(" - {:<20s} {:>8d} bytes em {:>4d} pacotes".format(a.nome, a.tamanho, a.totalPacotes))
        print("=" * 60)
        logger.separador("fim da execução - sucesso={}".format(sucesso))

    except KeyboardInterrupt:
        print("\n[servidor] interrompido pelo usuário (Ctrl+C).")
    except Exception as erro:
        print("ops! :-\\")
        print(erro)
    finally:
        try:
            com.disable()
        except Exception:
            pass
        logger.fechar()
        print("Comunicação encerrada.")

    return sucesso


def main():
    args = parseArgs()
    rodarServidor(args.porta, args.falha, args.cenario)


if __name__ == "__main__":
    main()
