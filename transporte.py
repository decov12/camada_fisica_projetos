#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# Camada Física da Computação
# Projeto 4 - Camada de Transporte (datagramas confiáveis + checksum)
#
# Fica "em cima" da camada de enlace (enlace.py) e "embaixo" das aplicações
# servidor.py / cliente.py. É aqui que moram as regras de:
#   - montar/enviar um datagrama (usa protocolo.py) e registrar cada envio
#     no arquivo de log
#   - ler um datagrama completo do fluxo de bytes recebido, validando
#     CRC-16 e o marcador de fim de pacote (EOP), com re-sincronismo caso
#     algo saia da posição esperada, também registrando cada recebimento
#     no log
#   - requisito 2 do Projeto 4: quando o CRC do payload recebido não bate
#     com o CRC que veio no head, esta camada AUTOMATICAMENTE devolve um
#     pacote TYPE_DATA_CRC_ERROR para quem enviou, pedindo reenvio - e do
#     lado de quem enviou, ao reconhecer esse pacote de volta, retransmite
#     IMEDIATAMENTE (sem esperar o timeout normal estourar)
#   - envio "confirmado": manda o datagrama e fica aguardando o ACK
#     correspondente, retransmitindo em caso de timeout (é assim que o
#     projeto se recupera de um fio desconectado: ele nunca desiste,
#     apenas insiste até a confirmação chegar)
#   - injeção de falha proposital (só na 1a tentativa de um envio
#     confirmado) usada pelo servidor para demonstrar os cenários exigidos
#     no enunciado (erro de ordem / erro de CRC)
####################################################

import time
import threading

import protocolo as proto


class Transporte(object):

    def __init__(self, com, apelido="", timeoutAck=1.5, logPrefix=None, logger=None):
        self.com = com
        self.apelido = apelido
        self.timeoutAck = timeoutAck
        self.txLock = threading.Lock()
        self.logPrefix = logPrefix or apelido
        self.logger = logger          # instância de log.Logger (ou None)
        self.totalPacotesFn = None    # fn(fileId) -> total de pacotes do arquivo (ou None)

    def setTotalPacotesFn(self, fn):
        """ Define uma função fileId -> total de pacotes do arquivo, usada
        só para preencher a coluna 'total_pacotes' do log de pacotes DATA. """
        self.totalPacotesFn = fn

    # -------------------------------------------------------------
    # Envio "cru" de um datagrama (sem esperar resposta)
    # -------------------------------------------------------------
    def enviar(self, tipo, fileId, seq, payload=b"", more=False, retx=False, corromperPayload=False):
        payload = payload or b""
        frame = proto.build(tipo, fileId, seq, payload, more=more, retx=retx)

        obs = ""
        if corromperPayload and len(payload) > 0:
            # FALHA PROPOSITAL (--falha crc): corrompe o(s) byte(s) do
            # payload DEPOIS do checksum já calculado sobre o payload
            # original, ou seja, o head vai com o CRC "certo" mas os bytes
            # que realmente saem no fio são outros - exatamente o cenário
            # que o requisito 2 do enunciado pede para detectar.
            frame = bytearray(frame)
            frame[proto.HEAD_LEN] ^= 0xFF
            if len(frame) > proto.HEAD_LEN + 1:
                frame[proto.HEAD_LEN + 1] ^= 0xFF
            frame = bytes(frame)
            obs = "FALHA_CRC_INJETADA_DE_PROPOSITO"
            self._log("[FALHA PROPOSITAL] corrompendo o payload do pacote {} (arquivo {}, seq {}) "
                       "de propósito, para demonstrar a detecção de erro de CRC".format(
                           proto.typeName(tipo), fileId, seq))

        with self.txLock:
            # espera o transmissor da camada de enlace ficar livre antes de
            # sobrepor o buffer de envio com um novo quadro
            while self.com.tx.getIsBussy():
                time.sleep(0.001)
            self.com.sendData(frame)
            while self.com.tx.getIsBussy():
                time.sleep(0.001)

        self._registrarLog("envio", tipo, fileId, seq, payload, len(frame), retx=retx, obs=obs)

    # -------------------------------------------------------------
    # Leitura de um datagrama completo (bloqueia até 'timeout' segundos)
    # Retorna:
    #   None                        -> nada chegou dentro do timeout
    #   ("ERRO", None)              -> quadro corrompido/fora de sincronismo
    #                                   (não deu nem para identificar o head)
    #   ("ERRO_CRC", info, payload) -> head válido, mas o CRC do payload não
    #                                   bate (requisito 2 do enunciado) - um
    #                                   TYPE_DATA_CRC_ERROR já foi mandado de
    #                                   volta automaticamente pedindo reenvio
    #   (headInfo, payload)         -> quadro válido
    # -------------------------------------------------------------
    def receber(self, timeout=None):
        if timeout is None:
            timeout = self.timeoutAck
        rx = self.com.rx

        headBytes = rx.getNDataTimeout(proto.HEAD_LEN, timeout)
        if headBytes is None:
            return None

        try:
            info = proto.parseHead(headBytes)
        except proto.DatagramError:
            self._resync()
            return ("ERRO", None)

        if info["len"] > proto.MAX_PAYLOAD:
            self._log("[ERRO] tamanho de payload inválido no head recebido, tentando re-sincronizar")
            self._resync()
            return ("ERRO", None)

        payloadBytes = rx.getNDataTimeout(info["len"], timeout)
        if payloadBytes is None:
            # cabeçalho chegou mas o resto não completou a tempo: mais
            # provável em caso de desconexão bem no meio de um pacote
            return None

        eop = rx.getNDataTimeout(proto.EOP_LEN, timeout)
        if eop is None:
            return None

        if eop != proto.EOP:
            self._log("[ERRO] EOP inválido, quadro fora de sincronismo, re-sincronizando...")
            self._resync()
            return ("ERRO", None)

        bytesTotal = proto.HEAD_LEN + len(payloadBytes) + proto.EOP_LEN

        if not proto.validatePayload(info, payloadBytes):
            crcRecalculado = proto.checksum(payloadBytes)
            self._log("[ERRO DE CRC] pacote {} do arquivo {} (seq {}) chegou com CRC invalido "
                       "(recebido no head: {:04X}, recalculado a partir dos dados recebidos: {:04X}) "
                       "- avisando o remetente e pedindo reenvio".format(
                           proto.typeName(info["type"]), info["fileId"], info["seq"],
                           info["checksum"], crcRecalculado))
            self._registrarLog("receb", info["type"], info["fileId"], info["seq"], payloadBytes,
                                bytesTotal, retx=info["retx"], obs="CRC_INVALIDO")
            # requisito 2 do enunciado: avisa quem enviou que o CRC não
            # bateu, pedindo o reenvio do MESMO pacote (fileId/seq). Não
            # faz isso se o próprio pacote corrompido já era um aviso de
            # erro de CRC, para não entrar num loop de "erro sobre erro".
            if info["type"] != proto.TYPE_DATA_CRC_ERROR:
                self.enviar(proto.TYPE_DATA_CRC_ERROR, info["fileId"], info["seq"], b"")
            return ("ERRO_CRC", info, payloadBytes)

        self._registrarLog("receb", info["type"], info["fileId"], info["seq"], payloadBytes,
                            bytesTotal, retx=info["retx"])
        return (info, payloadBytes)

    def _resync(self):
        """ Procura o marcador EOP no que já está no buffer e descarta tudo
        até ele (inclusive), para tentar realinhar com o próximo datagrama. """
        rx = self.com.rx
        n = rx.getBufferLen()
        if n == 0:
            return
        buf = rx.peekBuffer(n)
        idx = buf.find(proto.EOP)
        if idx != -1:
            rx.getBuffer(idx + proto.EOP_LEN)
        else:
            # ainda não achamos o marcador; descarta o que já se sabe ser lixo
            # mas mantém os últimos bytes (podem ser o começo do EOP)
            manter = proto.EOP_LEN - 1
            if n > manter:
                rx.getBuffer(n - manter)

    def _log(self, msg):
        if self.logPrefix:
            print("[{}] {}".format(self.logPrefix, msg))
        else:
            print(msg)

    def _registrarLog(self, direcao, tipo, fileId, seq, payload, bytesTotal, retx=False, obs=""):
        """ Escreve uma linha no arquivo de log (item 3 do enunciado), se um
        logger tiver sido configurado. """
        if self.logger is None:
            return
        cat = proto.categoria(tipo)
        if tipo in (proto.TYPE_DATA, proto.TYPE_DATA_CRC_ERROR):
            pacote = seq + 1
            total = self.totalPacotesFn(fileId) if self.totalPacotesFn else None
            total = total if total is not None else "-"
            crc = "{:04X}".format(proto.checksum(payload))
        else:
            pacote, total, crc = "-", "-", "-"
        obsFinal = obs
        if retx:
            obsFinal = (obsFinal + " RETX").strip()
        self.logger.registrar(direcao, proto.typeName(tipo), cat, bytesTotal, pacote, total, crc, obsFinal)

    # -------------------------------------------------------------
    # Envio confiável: reenvia até receber o ACK esperado. Se durante a
    # espera chegar uma mensagem de controle (PAUSE/ABORT) inesperada, a
    # chamada devolve o controle para quem chamou tratar antes de insistir.
    # Também reage a um TYPE_DATA_CRC_ERROR referente a este mesmo pacote
    # retransmitindo NA HORA, sem esperar o timeout normal.
    #
    # injecaoFalha (opcional): callable(tipo, fileId, seq, payload) ->
    #   (tipo, fileId, seq, payload), aplicado só na 1a tentativa (tentativa
    #   == 0) - usado pelo servidor para demonstrar o cenário "--falha
    #   ordem" (manda um pacote com o SEQ trocado de propósito).
    # corromperCrcNaPrimeiraTentativa (opcional): corrompe o payload no fio
    #   só na 1a tentativa - usado para demonstrar "--falha crc".
    # -------------------------------------------------------------
    def enviarConfirmado(self, tipo, fileId, seq, payload, tipoAck,
                          onTimeout=None, tiposDesviaveis=(),
                          injecaoFalha=None, corromperCrcNaPrimeiraTentativa=False):
        tentativa = 0
        while True:
            tipoEnv, fileIdEnv, seqEnv, payloadEnv = tipo, fileId, seq, payload
            if tentativa == 0 and injecaoFalha is not None:
                tipoEnv, fileIdEnv, seqEnv, payloadEnv = injecaoFalha(tipoEnv, fileIdEnv, seqEnv, payloadEnv)

            corromper = bool(corromperCrcNaPrimeiraTentativa and tentativa == 0)
            self.enviar(tipoEnv, fileIdEnv, seqEnv, payloadEnv, retx=(tentativa > 0), corromperPayload=corromper)
            resp = self.receber(self.timeoutAck)

            if resp is None:
                tentativa += 1
                if onTimeout:
                    onTimeout(tentativa)
                else:
                    self._log("[timeout] sem resposta para {} (arquivo {}, seq {}) - tentativa {} "
                               "- verifique se o fio/porta está conectado...".format(
                                   proto.typeName(tipo), fileId, seq, tentativa))
                continue

            tag = resp[0]

            if tag == "ERRO":
                # pacote corrompido (sem head legível) chegou no lugar do
                # ACK esperado: apenas tenta de novo (vai retransmitir)
                tentativa += 1
                continue

            if tag == "ERRO_CRC":
                # a RESPOSTA que chegou (o ACK, por exemplo) veio com CRC
                # inválido - um TYPE_DATA_CRC_ERROR já foi disparado de
                # volta automaticamente lá dentro de receber(); aqui só
                # retransmitimos o pacote original.
                tentativa += 1
                self._log("[CRC] a resposta recebida veio corrompida - retransmitindo {} (arquivo {}, "
                          "seq {})...".format(proto.typeName(tipo), fileId, seq))
                continue

            info, pl = resp

            if info["type"] == proto.TYPE_DATA_CRC_ERROR and info["fileId"] == fileId and info["seq"] == seq:
                # requisito 2 do enunciado: o outro lado avisou que ESTE
                # pacote chegou com CRC errado -> retransmite imediatamente,
                # sem esperar o timeout normal estourar.
                tentativa += 1
                self._log("[CRC] o destinatário avisou erro de CRC no pacote {} (arquivo {}, seq {}) "
                          "- retransmitindo imediatamente...".format(proto.typeName(tipo), fileId, seq))
                continue

            if info["type"] == tipoAck and info["fileId"] == fileId and info["seq"] == seq:
                return ("OK", info, pl)

            if info["type"] in tiposDesviaveis:
                return ("DESVIO", info, pl)

            # ack duplicado/antigo ou mensagem sem relação: ignora e volta a
            # aguardar (sem contar como nova tentativa de timeout)
            continue

    def esperarTipo(self, tiposEsperados, timeout=None):
        """ Bloqueia até chegar um datagrama de um dos tipos esperados
        (ignorando/registrando o que não bater), ou até estourar o timeout. """
        fimEspera = None if timeout is None else (time.time() + timeout)
        while True:
            restante = None if fimEspera is None else max(0.05, fimEspera - time.time())
            if fimEspera is not None and restante <= 0:
                return None
            resp = self.receber(restante)
            if resp is None:
                if fimEspera is None:
                    continue
                return None
            tag = resp[0]
            if tag == "ERRO" or tag == "ERRO_CRC":
                continue
            info, pl = resp
            if info["type"] in tiposEsperados:
                return (info, pl)
            # mensagem inesperada nesse ponto do protocolo: loga e ignora
            self._log("[aviso] mensagem inesperada ({}) recebida enquanto aguardava {}".format(
                proto.typeName(info["type"]), [proto.typeName(t) for t in tiposEsperados]))

    # -------------------------------------------------------------
    # Troca request/response usada na fase de handshake/escolha de
    # arquivos: envia uma mensagem de controle e aguarda a resposta
    # (que pode vir fragmentada em vários pacotes de texto). Se nada
    # voltar dentro do timeout - ou se chegar um TYPE_DATA_CRC_ERROR
    # referente a esta mensagem - retransmite a MESMA requisição (mesmo
    # seq): é assim que perguntas do handshake sobrevivem a uma perda ou
    # corrupção pontual de pacote.
    # -------------------------------------------------------------
    def trocaControle(self, tipoEnvio, fileId, seq, payload, tiposRespEsperados):
        tentativa = 0
        while True:
            self.enviar(tipoEnvio, fileId, seq, payload, retx=(tentativa > 0))
            partes = []
            primeiro = None
            prazo = time.time() + self.timeoutAck
            crcErro = False
            while True:
                restante = prazo - time.time()
                if restante <= 0:
                    break
                resp = self.receber(restante)
                if resp is None:
                    break
                tag = resp[0]
                if tag == "ERRO" or tag == "ERRO_CRC":
                    continue
                info, pl = resp
                if info["type"] == proto.TYPE_DATA_CRC_ERROR and info["fileId"] == fileId and info["seq"] == seq:
                    crcErro = True
                    break
                if info["type"] not in tiposRespEsperados or info["seq"] != seq:
                    # mensagem de outra rodada/contexto: ignora e continua
                    # esperando dentro do mesmo prazo
                    continue
                partes.append(pl)
                primeiro = info
                prazo = time.time() + self.timeoutAck
                if not info["more"]:
                    return (primeiro, b"".join(partes).decode("utf-8", errors="replace"))
            tentativa += 1
            if crcErro:
                self._log("[CRC] outro lado avisou erro de CRC para {} - retransmitindo...".format(
                    proto.typeName(tipoEnvio)))
            else:
                self._log("[timeout] sem resposta para {} - tentativa {}, retransmitindo...".format(
                    proto.typeName(tipoEnvio), tentativa))

    # -------------------------------------------------------------
    # Mensagens de texto que podem ultrapassar MAX_PAYLOAD: fragmenta em
    # vários pacotes usando a flag MORE e remonta do outro lado.
    # -------------------------------------------------------------
    def enviarTexto(self, tipo, fileId, seq, texto):
        dados = texto.encode("utf-8")
        pedacos = [dados[i:i + proto.MAX_PAYLOAD] for i in range(0, len(dados), proto.MAX_PAYLOAD)] or [b""]
        for i, pedaco in enumerate(pedacos):
            more = (i < len(pedacos) - 1)
            self.enviar(tipo, fileId, seq, pedaco, more=more)

    def receberTexto(self, tiposEsperados, timeout=None):
        partes = []
        while True:
            r = self.esperarTipo(tiposEsperados, timeout)
            if r is None:
                return None
            info, pl = r
            partes.append(pl)
            if not info["more"]:
                return (info, b"".join(partes).decode("utf-8", errors="replace"))
