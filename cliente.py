#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# Camada Física da Computação
# Projeto 4 - Aplicação CLIENTE (checksum)
#
# Igual ao cliente do Projeto 3 (recebe os arquivos escolhidos, confirma
# cada pacote, pausa/retoma/aborta) + o que o Projeto 4 acrescenta:
#   - toda vez que um pacote chega com CRC inválido, a própria camada de
#     transporte (transporte.py::receber) já detecta e devolve um
#     TYPE_DATA_CRC_ERROR para o servidor pedindo reenvio - aqui só
#     precisamos reconhecer esse caso (tag "ERRO_CRC") e seguir esperando
#     o pacote correto chegar, sem travar nem corromper o arquivo.
#   - cada pacote enviado/recebido é registrado no log (log.py).
####################################################

import os
import sys
import struct
import argparse

from enlace import enlace
from transporte import Transporte
from teclado import LeitorTeclado
from log import Logger, nomeArquivoLog
import protocolo as proto

ARQUIVOS_DIR = "arquivos_cliente"
LOGS_DIR = "logs"
CONTROL = proto.CONTROL_FILE_ID


def parseArgs():
    p = argparse.ArgumentParser(description="Cliente - Projeto 4 (Checksum)")
    p.add_argument("porta", nargs="?", default="COM4",
                    help="porta serial do Arduino do cliente (ex: COM4, /dev/ttyACM0). "
                         "No modo de teste sem hardware, use o nome da porta mock (ex: MOCKCLIENT).")
    p.add_argument("--cenario", default=None,
                    help="nome livre para identificar este log (deve bater com o --cenario do servidor)")
    return p.parse_args()


def parseLista(texto):
    aviso = None
    if texto.startswith("AVISO:"):
        aviso, texto = texto.split(";", 1)
        aviso = aviso[len("AVISO:"):]
    if not texto.startswith("LISTA:"):
        return aviso, []
    corpo = texto[len("LISTA:"):]
    arquivos = []
    for item in [i for i in corpo.split(";") if i]:
        try:
            idxStr, resto = item.split(")", 1)
            idx = int(idxStr.strip())
            nomeParte, tamParte = resto.strip().rsplit("(", 1)
            nome = nomeParte.strip()
            tamanho = int(tamParte.strip().rstrip(")").split()[0])
            arquivos.append((idx, nome, tamanho))
        except (ValueError, IndexError):
            continue
    return aviso, arquivos


def imprimirLista(arquivos, escolhidos=()):
    print("\nArquivos disponíveis no servidor:")
    for idx, nome, tam in arquivos:
        marca = "  (já escolhido)" if idx in escolhidos else ""
        print("  {}) {:<25s} {:>8d} bytes{}".format(idx, nome, tam, marca))
    print()


def negociarEscolha(t, escolhaAutomatica=None):
    """ escolhaAutomatica: quando informado (lista de índices), pula os
    input() e escolhe automaticamente esses arquivos, nessa ordem - usado
    pelo harness de testes sem hardware (teste_sem_hardware/) para rodar
    os cenários sem precisar de teclado. Em uso normal (None) pergunta
    tudo interativamente, como antes. """
    fila = list(escolhaAutomatica) if escolhaAutomatica is not None else None

    seq = 0
    print("Contatando o servidor (HELLO)...")
    _info, texto = t.trocaControle(proto.TYPE_HELLO, CONTROL, seq, b"", [proto.TYPE_HELLO_ACK])
    seq += 1
    print("<< servidor: {}\n".format(texto))

    print("Solicitando lista de arquivos disponíveis...")
    _info, texto = t.trocaControle(proto.TYPE_LIST_REQ, CONTROL, seq, b"", [proto.TYPE_LIST_RESP])
    seq += 1
    aviso, arquivos = parseLista(texto)
    if aviso:
        print("[AVISO] {}".format(aviso))
    nomesPorIdx = {i: n for i, n, t_ in arquivos}
    tamanhosPorIdx = {i: t_ for i, n, t_ in arquivos}
    imprimirLista(arquivos)

    escolhidos = []
    while True:
        idx = None
        if fila is not None:
            idx = fila.pop(0) if fila else next(iter(nomesPorIdx))
        while idx is None:
            bruto = input("Escolha o número do arquivo que deseja baixar: ").strip()
            if not bruto.isdigit() or int(bruto) not in nomesPorIdx:
                print("Índice inválido, tente novamente.")
                continue
            idx = int(bruto)

        info, texto = t.trocaControle(proto.TYPE_CHOOSE, idx, seq, b"", [proto.TYPE_CHOOSE_ACK])
        seq += 1
        print("<< servidor: {}\n".format(texto))
        if idx not in escolhidos:
            escolhidos.append(idx)

        if fila is not None:
            querMais = len(fila) > 0 or len(escolhidos) < 2
        else:
            resp = input("Deseja adicionar outro arquivo? (s/n): ").strip().lower()
            querMais = resp.startswith("s")
        if not querMais and len(escolhidos) < 2:
            print("(é necessário escolher ao menos 2 arquivos antes de finalizar - "
                  "vamos escolher mais um)")
            querMais = True

        payload = bytes([1 if querMais else 0])
        info, texto = t.trocaControle(proto.TYPE_CHOOSE_MORE, CONTROL, seq, payload,
                                       [proto.TYPE_LIST_RESP, proto.TYPE_START])
        seq += 1

        if info["type"] == proto.TYPE_START:
            print("<< servidor: {}\n".format(texto))
            return escolhidos, nomesPorIdx, tamanhosPorIdx

        aviso, arquivos = parseLista(texto)
        if aviso:
            print("[AVISO] {}".format(aviso))
        imprimirLista(arquivos, escolhidos)


def receberArquivos(t, escolhidos, nomesPorIdx, tamanhosPorIdx, usarTeclado=True):
    os.makedirs(ARQUIVOS_DIR, exist_ok=True)
    estado = {idx: {
        "nome": nomesPorIdx[idx],
        "tamanho_esperado": tamanhosPorIdx[idx],
        "dados": bytearray(),
        "pacotes": 0,
        "seq_esperado": 0,
        "concluido": False,
        "total_pacotes_final": None,
    } for idx in escolhidos}

    # deixa o logger do servidor de "total de pacotes" ciente da estimativa
    # (usado só para a coluna 'total_pacotes' do log deste lado; o valor
    # exato vem confirmado depois, no FILE_END)
    totaisEstimados = {idx: max(1, (tamanhosPorIdx[idx] + proto.MAX_PAYLOAD - 1) // proto.MAX_PAYLOAD)
                        for idx in escolhidos}
    t.setTotalPacotesFn(lambda fid: totaisEstimados.get(fid))

    leitor = LeitorTeclado() if usarTeclado else None
    if leitor:
        leitor.iniciar()
    print("--- Recebendo arquivos ---")
    if usarTeclado:
        print("    (a qualquer momento: [p] pausar | [r] retomar | [a] abortar)\n")

    pausadoLocal = False
    abortado = False
    concluidoTudo = False
    seqCtrl = 500000

    try:
        while not concluidoTudo and not abortado:
            tecla = leitor.getKey() if leitor else None
            if tecla == "p" and not pausadoLocal:
                pausadoLocal = True
                t.enviar(proto.TYPE_PAUSE, CONTROL, seqCtrl, b"")
                seqCtrl += 1
                print("\n>> [tecla P] solicitando pausa ao servidor...")
            elif tecla == "r" and pausadoLocal:
                pausadoLocal = False
                t.enviar(proto.TYPE_RESUME, CONTROL, seqCtrl, b"")
                seqCtrl += 1
                print("\n>> [tecla R] solicitando retomada ao servidor...")
            elif tecla == "a":
                t.enviar(proto.TYPE_ABORT, CONTROL, seqCtrl, b"")
                seqCtrl += 1
                print("\n>> [tecla A] solicitando abortar a transmissão...")
                abortado = True
                break

            resp = t.receber(timeout=0.3)
            if resp is None:
                continue

            tag = resp[0]
            if tag == "ERRO":
                # quadro corrompido a ponto de nem dar pra identificar o
                # head (ou EOP fora do lugar): já foi re-sincronizado
                # dentro de receber(), só seguimos o loop.
                continue
            if tag == "ERRO_CRC":
                # requisito 2 do enunciado: chegou um pacote com o CRC do
                # payload não batendo. O transporte.py já mandou de volta
                # o TYPE_DATA_CRC_ERROR pedindo reenvio automaticamente -
                # aqui só avisamos no console e continuamos esperando o
                # servidor reenviar o pacote certinho.
                infoErro = resp[1]
                print("<< [CRC INVÁLIDO] pacote do arquivo {} (seq {}) chegou corrompido -> "
                      "pedido de reenvio já foi enviado ao servidor".format(
                          infoErro["fileId"], infoErro["seq"]))
                continue

            info, payload = resp
            tipo, fileId, seq = info["type"], info["fileId"], info["seq"]

            if tipo == proto.TYPE_DATA:
                st = estado.get(fileId)
                if st is None:
                    continue
                if seq == st["seq_esperado"]:
                    st["dados"].extend(payload)
                    st["pacotes"] += 1
                    st["seq_esperado"] += 1
                    print("<< [{}] pacote {} recebido ({} bytes, CRC ok) -> ACK enviado".format(
                        st["nome"], seq, len(payload)))
                    t.enviar(proto.TYPE_DATA_ACK, fileId, seq, b"")
                elif seq < st["seq_esperado"]:
                    print("<< [{}] pacote {} duplicado (retransmissão do servidor) -> reenviando ACK".format(
                        st["nome"], seq))
                    t.enviar(proto.TYPE_DATA_ACK, fileId, seq, b"")
                else:
                    # pacote fora de ordem (--falha ordem, ou perda real de
                    # pacote): NÃO confirma. O servidor vai perceber que o
                    # ACK do seq esperado não chegou, e retransmitir esse
                    # seq - a transmissão se corrige sozinha e termina bem.
                    print("[aviso] pacote FORA DE ORDEM em '{}' (esperado seq {}, recebido seq {}) "
                          "- ignorado, aguardando o servidor retransmitir o pacote certo".format(
                              st["nome"], st["seq_esperado"], seq))

            elif tipo == proto.TYPE_FILE_END:
                st = estado.get(fileId)
                if st is not None and not st["concluido"]:
                    totalPacotes = struct.unpack(">I", payload)[0] if len(payload) >= 4 else st["pacotes"]
                    st["total_pacotes_final"] = totalPacotes
                    st["concluido"] = True
                    caminho = os.path.join(ARQUIVOS_DIR, st["nome"])
                    with open(caminho, "wb") as f:
                        f.write(st["dados"])
                    print(">> Arquivo '{}' salvo em '{}' ({} bytes recebidos, {} pacotes)\n".format(
                        st["nome"], caminho, len(st["dados"]), totalPacotes))
                t.enviar(proto.TYPE_FILE_END_ACK, fileId, seq, b"")

            elif tipo == proto.TYPE_ALL_DONE:
                t.enviar(proto.TYPE_ALL_DONE_ACK, CONTROL, seq, b"")
                concluidoTudo = True

            elif tipo == proto.TYPE_PAUSE_ACK:
                print(">> Servidor confirmou a pausa. Pressione [r] para retomar.")
            elif tipo == proto.TYPE_RESUME_ACK:
                print(">> Servidor confirmou a retomada. Transmissão continua.")
            elif tipo == proto.TYPE_ABORT_ACK:
                print(">> Servidor confirmou o abort.")
                abortado = True
    finally:
        if leitor:
            leitor.parar()

    return estado, abortado


def imprimirResumo(estado, abortado):
    print("=" * 60)
    if abortado:
        print(" RESUMO DA TRANSMISSÃO (CLIENTE) - abortada pelo usuário")
    else:
        print(" RESUMO DA TRANSMISSÃO (CLIENTE) - concluída com sucesso")
    print("=" * 60)
    for st in estado.values():
        status = "OK" if st["concluido"] else "INCOMPLETO"
        print(" - {:<20s} {:>8d}/{:<8d} bytes  {:>4d} pacotes  [{}]".format(
            st["nome"], len(st["dados"]), st["tamanho_esperado"], st["pacotes"], status))
    print("=" * 60)


def rodarCliente(porta, cenario=None, escolhaAutomatica=None, usarTeclado=True, logsDir=LOGS_DIR):
    """ Roda o cliente por completo (handshake + recepção) numa porta dada.
    Separado de main() para poder ser chamado tanto pela linha de comando
    quanto pelo harness de testes sem hardware
    (teste_sem_hardware/executar_demo_local.py). Retorna (estado, abortado)
    ou (None, None) se ocorreu um erro inesperado. """
    print("#" * 60)
    print(" CLIENTE - Projeto 4 - Checksum (CRC-16) + Log")
    print(" Porta serial: {}".format(porta))
    print("#" * 60)

    caminhoLog = nomeArquivoLog(logsDir, "cliente", cenario)
    logger = Logger(caminhoLog, apelido="CLIENTE", cenario=cenario)
    print("Log desta execução: {}".format(caminhoLog))

    com = enlace(porta)
    t = Transporte(com, apelido="CLIENTE", timeoutAck=1.5, logger=logger)
    estado, abortado = None, None

    try:
        com.enable()
        print("Comunicação aberta.\n")

        escolhidos, nomesPorIdx, tamanhosPorIdx = negociarEscolha(t, escolhaAutomatica)
        estado, abortado = receberArquivos(t, escolhidos, nomesPorIdx, tamanhosPorIdx, usarTeclado)
        imprimirResumo(estado, abortado)
        logger.separador("fim da execução - abortado={}".format(abortado))

    except KeyboardInterrupt:
        print("\n[cliente] interrompido pelo usuário (Ctrl+C).")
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

    return estado, abortado


def main():
    args = parseArgs()
    rodarCliente(args.porta, args.cenario)


if __name__ == "__main__":
    main()
