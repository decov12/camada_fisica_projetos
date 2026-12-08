# Transferência confiável de arquivos via comunicação serial

Protocolo cliente-servidor em Python para transferir arquivos por datagramas entre dois Arduinos, com detecção de erros e retransmissão. Desenvolvido na disciplina de Camada Física da Computação (esta versão corresponde ao Projeto 4, construído sobre o Projeto 3).

## Funcionalidades

- Handshake e escolha dos arquivos pelo cliente
- Transmissão de vários arquivos, confirmada por ACK, com timeout e retransmissão
- Verificação de integridade com CRC-16/XMODEM (`binascii.crc_hqx`) e pedido imediato de reenvio
- Pausar (`p`), retomar (`r`) e abortar (`a`) a transmissão
- Recuperação após desconexão do fio
- Log de cada pacote enviado e recebido
- Injeção de falhas para demonstração (`--falha ordem`, `--falha crc`)

## Formato do datagrama

| HEAD | PAYLOAD | EOP |
| --- | --- | --- |
| 12 bytes: tipo, arquivo, sequência, tamanho, flags, CRC, reservado | 0 a 100 bytes | 4 bytes |

## Organização

| Arquivo | Responsabilidade |
| --- | --- |
| `servidor.py`, `cliente.py` | Aplicação |
| `transporte.py` | Entrega confiável |
| `protocolo.py` | Montagem e leitura dos datagramas |
| `enlace*.py`, `interfaceFisica.py` | Camadas de enlace e física |
| `log.py`, `teclado.py` | Registro e comandos do teclado |
| `teste_sem_hardware/` | Simulação sem Arduino |

## Como executar

**Sem hardware**, simulando os quatro cenários (normal, erro de ordem, erro de CRC e interrupção física):

```bash
cd teste_sem_hardware
python3 executar_demo_local.py
```

**Com dois Arduinos** configurados como ponte serial (requer `pyserial`):

```bash
pip install pyserial
python -m serial.tools.list_ports   # identifica as portas
python servidor.py COM3
python cliente.py COM4              # em outro terminal
```
