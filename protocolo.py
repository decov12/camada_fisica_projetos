#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# Camada Física da Computação
# Projeto 4 - Checksum
#
# Este módulo define o formato do datagrama usado por cima da camada de
# enlace já pronta (enlace.py / enlaceTx.py / enlaceRx.py / interfaceFisica.py)
# e não conhece nada sobre serial: ele só sabe montar (encode) e desmontar
# (decode) pacotes de bytes.
#
# Formato do datagrama (herdado do Projeto 3, sem mudanças):
#
#   [ HEAD (12 bytes) ] [ PAYLOAD (0-100 bytes) ] [ EOP (4 bytes) ]
#
# HEAD (12 bytes, todos campos multi-byte em big-endian):
#   byte 0      -> TYPE     : tipo da mensagem (ver dicionário TYPE_*)
#   byte 1      -> FILE_ID  : identifica a qual arquivo o pacote pertence
#                              (0..254). 0xFF = mensagem de controle, não
#                              associada a nenhum arquivo específico.
#   bytes 2-5   -> SEQ      : número de sequência (32 bits). Para pacotes
#                              DATA é a sequência do pacote DENTRO do
#                              arquivo. Para mensagens de controle é um
#                              número de sequência "global" da conversa,
#                              usado para descartar duplicatas.
#   bytes 6-7   -> LEN      : tamanho do payload (16 bits, 0-100)
#   byte 8      -> FLAGS    : bit0 = MORE (há mais fragmentos da mesma
#                              mensagem lógica); bit1 = RETX (indica que
#                              este pacote é uma retransmissão, só para fins
#                              de log/depuração)
#   bytes 9-10  -> CHECKSUM : CRC-16 (crc_hqx, da biblioteca padrão binascii
#                              do Python - não implementamos o algoritmo,
#                              só usamos a função pronta) calculado sobre o
#                              PAYLOAD (só o payload, como pede o enunciado)
#   byte 11     -> RESERVED : reservado / padding, sempre 0x00
#
# EOP (4 bytes): sequência fixa de fechamento, usada como verificação extra
# de que o datagrama terminou corretamente (permite detectar perda de
# sincronismo entre as partes).
#
# ---------------------------------------------------------------
# O QUE MUDOU NO PROJETO 4 EM RELAÇÃO AO PROJETO 3
# ---------------------------------------------------------------
# O checksum (CRC-16 do payload, requisito 1 do enunciado) já existia desde
# o Projeto 3 - todo datagrama já carrega os 2 bytes de CHECKSUM no head.
# O que faltava, e foi adicionado agora, é o requisito 2: quando quem
# recebe um pacote detecta que o CRC enviado não bate com o CRC calculado,
# ele deve devolver uma mensagem (pacote) avisando do erro e pedindo
# reenvio. Para isso foi criado o tipo TYPE_DATA_CRC_ERROR abaixo - veja
# transporte.py (função receber()) para a lógica completa.
####################################################

import struct
import binascii

HEAD_LEN = 12
EOP = b'\xAA\x55\xA5\x5A'
EOP_LEN = len(EOP)
MAX_PAYLOAD = 100

# ---------------------------------------------------------------
# Tipos de mensagem (byte 0 do head)
# ---------------------------------------------------------------
TYPE_HELLO           = 0x01   # client -> server : "está vivo?"
TYPE_HELLO_ACK        = 0x02   # server -> client : "sim, estou vivo"
TYPE_LIST_REQ         = 0x03   # client -> server : "quais arquivos existem?"
TYPE_LIST_RESP        = 0x04   # server -> client : lista de arquivos (texto)
TYPE_CHOOSE           = 0x05   # client -> server : escolhe arquivo (FILE_ID = índice)
TYPE_CHOOSE_ACK       = 0x06   # server -> client : confirma escolha (texto)
TYPE_CHOOSE_MORE      = 0x07   # client -> server : 1 = quer escolher mais, 0 = não
TYPE_START            = 0x08   # server -> client : "vou iniciar a transmissão..."
TYPE_DATA             = 0x09   # server -> client : pedaço de arquivo
TYPE_DATA_ACK         = 0x0A   # client -> server : confirma recebimento do pacote (CRC ok)
TYPE_FILE_END         = 0x0B   # server -> client : fim de um arquivo (payload = nro de pacotes)
TYPE_FILE_END_ACK     = 0x0C   # client -> server : confirma fim do arquivo
TYPE_ALL_DONE         = 0x0D   # server -> client : todos os arquivos concluídos
TYPE_ALL_DONE_ACK     = 0x0E   # client -> server
TYPE_PAUSE            = 0x0F   # client -> server : pausar transmissão
TYPE_PAUSE_ACK        = 0x10
TYPE_RESUME           = 0x11   # client -> server : retomar transmissão
TYPE_RESUME_ACK       = 0x12
TYPE_ABORT            = 0x13   # qualquer lado -> outro : abortar tudo
TYPE_ABORT_ACK        = 0x14
TYPE_KEEPALIVE        = 0x15   # usado para detectar fio desconectado/reconectado
TYPE_KEEPALIVE_ACK    = 0x16
TYPE_DATA_CRC_ERROR   = 0x17   # NOVO (Projeto 4): "o pacote fileId/seq chegou
                                # com CRC inválido, reenvie" - quem recebe
                                # QUALQUER pacote corrompido manda este tipo
                                # de volta, referenciando o fileId/seq que
                                # veio no head do pacote corrompido.
TYPE_ERROR            = 0xEE

CONTROL_FILE_ID = 0xFF

FLAG_MORE = 0x01
FLAG_RETX = 0x02

# nomes amigáveis para print/log
_TYPE_NAMES = {v: k.replace("TYPE_", "") for k, v in list(globals().items())
               if k.startswith("TYPE_") and isinstance(v, int)}

# tipos que representam uma confirmação "positiva" (ACK) de algum lado
_TIPOS_OK = {
    TYPE_HELLO_ACK, TYPE_CHOOSE_ACK, TYPE_DATA_ACK, TYPE_FILE_END_ACK,
    TYPE_ALL_DONE_ACK, TYPE_PAUSE_ACK, TYPE_RESUME_ACK, TYPE_ABORT_ACK,
    TYPE_KEEPALIVE_ACK,
}


def typeName(t):
    return _TYPE_NAMES.get(t, "0x{:02X}".format(t))


def categoria(t):
    """ Classificação "grossa" pedida no enunciado (dados? Ok? Erro?),
    usada na coluna 'categoria' do log. """
    if t == TYPE_DATA:
        return "DADOS"
    if t in (TYPE_DATA_CRC_ERROR, TYPE_ERROR):
        return "ERRO"
    if t in _TIPOS_OK:
        return "OK"
    return "CTRL"


def checksum(payload):
    """ CRC-16 do payload. Usa binascii.crc_hqx (CRC-16/XMODEM), que já
    vem pronto na biblioteca padrão do Python - exatamente como o
    enunciado autoriza ("apenas usar alguma biblioteca que o contenha"). """
    return binascii.crc_hqx(payload, 0xFFFF) & 0xFFFF


class DatagramError(Exception):
    pass


def build(tipo, fileId, seq, payload=b"", more=False, retx=False, checksumForcado=None):
    """ Monta os bytes crus (head+payload+eop) de um datagrama.

    checksumForcado: uso interno, só para os testes de injeção de falha de
    CRC (--falha crc) - permite declarar no head um CRC diferente do que
    realmente corresponde ao payload indo no fio, simulando corrupção de
    dados em trânsito sem precisar mexer em cabo nenhum. Em uso normal
    (checksumForcado=None) o CRC é sempre calculado corretamente. """
    if payload is None:
        payload = b""
    if len(payload) > MAX_PAYLOAD:
        raise DatagramError("payload maior que MAX_PAYLOAD ({} > {})".format(len(payload), MAX_PAYLOAD))

    flags = 0
    if more:
        flags |= FLAG_MORE
    if retx:
        flags |= FLAG_RETX

    chk = checksum(payload) if checksumForcado is None else (checksumForcado & 0xFFFF)

    head = struct.pack(
        ">BBIHBHB",
        tipo & 0xFF,
        fileId & 0xFF,
        seq & 0xFFFFFFFF,
        len(payload),
        flags,
        chk,
        0x00,
    )
    assert len(head) == HEAD_LEN, "head deve ter {} bytes, tem {}".format(HEAD_LEN, len(head))
    return head + payload + EOP


def parseHead(headBytes):
    """ Retorna um dicionário com os campos do head já decodificados. """
    if len(headBytes) != HEAD_LEN:
        raise DatagramError("head incompleto: {} bytes".format(len(headBytes)))
    tipo, fileId, seq, length, flags, chk, _reserved = struct.unpack(">BBIHBHB", headBytes)
    return {
        "type": tipo,
        "fileId": fileId,
        "seq": seq,
        "len": length,
        "more": bool(flags & FLAG_MORE),
        "retx": bool(flags & FLAG_RETX),
        "checksum": chk,
    }


def validatePayload(headInfo, payload):
    """ Confere se o checksum do payload recebido bate com o do head. """
    return checksum(payload) == headInfo["checksum"]
