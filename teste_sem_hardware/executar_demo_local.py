#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#####################################################
# Roda os 4 cenários exigidos no item 4 do enunciado do Projeto 4, no MESMO
# computador, SEM nenhum Arduino, usando a interfaceFisica "mock" desta
# pasta (que imita duas portas seriais ligadas por jumper:
# MOCKCLIENT <-> MOCKSERVER).
#
# Gera os arquivos de log DE VERDADE (em ../logs/) para cada cenário,
# exatamente como a rodagem com hardware geraria, e confere ao final que:
#   - a transmissão terminou com sucesso nos 4 cenários (mesmo com as
#     falhas propositais);
#   - os arquivos recebidos pelo cliente batem byte a byte com os
#     originais do servidor (prova de que o checksum protegeu a
#     integridade).
#
# Uso:
#   cd projeto4/teste_sem_hardware
#   python3 executar_demo_local.py
#####################################################

import os
import sys
import time
import threading

BASE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(BASE)

# a interfaceFisica MOCK desta pasta tem que ser encontrada ANTES da
# interfaceFisica real (que usa pyserial e exige um Arduino de verdade) ->
# como o Python resolve "import interfaceFisica" pela ordem do sys.path,
# colocamos BASE na frente de PROJ.
sys.path.insert(0, PROJ)
sys.path.insert(0, BASE)

# servidor.py/cliente.py usam caminhos relativos (arquivos_servidor/,
# arquivos_cliente/, logs/) - rodamos a partir da pasta do projeto4.
os.chdir(PROJ)

import interfaceFisica as fisicaMock  # noqa: E402  (a MOCK, achada por estar em BASE)
import servidor  # noqa: E402
import cliente   # noqa: E402

# índices (na listagem alfabética de arquivos_servidor/) escolhidos para o
# teste: dados.bin (0) e poema.txt (2) - dois arquivos pequenos, o
# suficiente pra exercitar múltiplos pacotes sem deixar o teste lento.
ARQUIVOS_ESCOLHIDOS = [0, 2]


def limparEstadoCompartilhado():
    fisicaMock._inboxes.clear()


def rodarCenario(falha):
    print("\n" + "=" * 72)
    print("CENÁRIO: --falha {}".format(falha))
    print("=" * 72)
    limparEstadoCompartilhado()

    resultadoServidor = {}

    def ladoServidor():
        resultadoServidor["sucesso"] = servidor.rodarServidor("MOCKSERVER", falha=falha, cenario=falha)

    tServidor = threading.Thread(target=ladoServidor, daemon=True)
    tServidor.start()
    time.sleep(0.3)  # dá tempo do servidor abrir a porta e ficar esperando o HELLO

    estadoCliente, abortado = cliente.rodarCliente(
        "MOCKCLIENT", cenario=falha, escolhaAutomatica=list(ARQUIVOS_ESCOLHIDOS), usarTeclado=False)

    tServidor.join(timeout=30)

    sucessoServidor = resultadoServidor.get("sucesso")
    sucessoCliente = (estadoCliente is not None) and (not abortado) and all(
        st["concluido"] for st in estadoCliente.values())

    ok = bool(sucessoServidor) and sucessoCliente
    print("\n--- resultado do cenário '{}': {} ---".format(falha, "PASSOU" if ok else "FALHOU"))
    return ok


def conferirArquivosIguais():
    """ Confere, byte a byte, que os arquivos recebidos pelo cliente no
    ÚLTIMO cenário rodado batem exatamente com os originais do servidor -
    prova de que o checksum protegeu a integridade mesmo com as falhas
    propositais no meio do caminho. """
    nomes = sorted(f for f in os.listdir("arquivos_servidor")
                    if os.path.isfile(os.path.join("arquivos_servidor", f)))
    ok = True
    for idx in ARQUIVOS_ESCOLHIDOS:
        if idx >= len(nomes):
            continue
        nome = nomes[idx]
        origem = os.path.join("arquivos_servidor", nome)
        destino = os.path.join("arquivos_cliente", nome)
        if not os.path.isfile(destino):
            print("[integridade] '{}' não foi recebido!".format(nome))
            ok = False
            continue
        with open(origem, "rb") as f1, open(destino, "rb") as f2:
            iguais = f1.read() == f2.read()
        print("[integridade] '{}': {}".format(nome, "OK (idêntico ao original)" if iguais else "DIFERENTE!"))
        ok = ok and iguais
    return ok


def main():
    cenarios = ["nenhuma", "ordem", "crc", "fisica"]
    resultados = {}
    for falha in cenarios:
        resultados[falha] = rodarCenario(falha)

    print("\n" + "=" * 72)
    print("RESUMO DOS 4 CENÁRIOS EXIGIDOS NO ITEM 4 DO ENUNCIADO")
    print("=" * 72)
    nomeCenario = {
        "nenhuma": "Transmissão sem nenhuma intercorrência",
        "ordem":   "Transmissão com erro na ordem dos pacotes enviados",
        "crc":     "Transmissão com erro de CRC",
        "fisica":  "Transmissão com interrupção física (fio) e reinício",
    }
    for falha in cenarios:
        print(" - {:<50s} {}".format(nomeCenario[falha], "PASSOU" if resultados[falha] else "FALHOU"))

    integridadeOk = conferirArquivosIguais()
    print(" - {:<50s} {}".format("Integridade final dos arquivos recebidos (byte a byte)",
                                  "OK" if integridadeOk else "FALHOU"))

    print("=" * 72)
    print("Logs gerados em: {}".format(os.path.join(PROJ, "logs")))
    print("=" * 72)

    tudoOk = all(resultados.values()) and integridadeOk
    if tudoOk:
        print("\nOs 4 cenários terminaram com sucesso e os arquivos recebidos batem "
              "byte a byte com os originais. Os logs de cada cenário estão em logs/, prontos "
              "para mostrar ao professor.")
    else:
        print("\nAlgum cenário não se comportou como esperado - revise os logs acima.")

    sys.exit(0 if tudoOk else 1)


if __name__ == "__main__":
    main()
