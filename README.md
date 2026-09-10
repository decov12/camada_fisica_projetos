# Projeto 4 - Checksum

Implementação do Projeto 4 (checksum/CRC-16 + log da transmissão) em cima
do protocolo de transmissão de arquivos por datagramas do Projeto 3
(handshake, escolha de arquivos, transmissão simultânea confirmada por
ACK, pause/resume/abort e recuperação de fio desconectado).

## O que o enunciado pedia x o que foi feito

**1) CRC-16 de 2 bytes no header, do payload, em todo pacote.**
Já existia desde o Projeto 3: `protocolo.py` calcula o checksum com
`binascii.crc_hqx` (CRC-16/XMODEM, da biblioteca padrão do Python - não
implementamos o algoritmo, só usamos a função pronta, como o enunciado
permite) e guarda o resultado no campo `CHECKSUM` (2 bytes) do head de
**todo** datagrama, calculado só sobre o payload.

**2) Se o CRC não bater, quem recebeu avisa e pede reenvio; se bater, a
resposta segue normalmente.** Isso é o que foi **adicionado** agora. Em
`transporte.py`, a função `receber()`:
- Se o checksum do payload recebido não bate com o do head, registra o
  erro no log e manda automaticamente de volta um pacote
  `TYPE_DATA_CRC_ERROR` (novo tipo, em `protocolo.py`) referenciando o
  mesmo `fileId`/`seq` do pacote corrompido, pedindo reenvio.
- Do lado de quem tinha enviado o pacote original, `enviarConfirmado()` e
  `trocaControle()` reconhecem esse `TYPE_DATA_CRC_ERROR` e retransmitem
  **imediatamente** o mesmo pacote (sem esperar o timeout normal
  estourar).
- Se o checksum bate, a resposta é o próprio `DATA_ACK` (ou o ACK
  correspondente ao tipo de mensagem), como já acontecia - "não houve
  incoerências e a transmissão segue".

Isso funciona nos dois sentidos (não só para pacotes `DATA`): qualquer
pacote que chegue corrompido - HELLO, CHOOSE, ACK, etc. - dispara o mesmo
mecanismo, porque a checagem/aviso está centralizada em
`Transporte.receber()`.

**3) Log em .txt de cada pacote enviado/recebido**, tanto no cliente
quanto no servidor. Implementado em `log.py` (classe `Logger`) e plugado
dentro de `Transporte.enviar()`/`Transporte.receber()`, então **todo**
pacote que passa pela camada de transporte - de handshake a dado - vira
uma linha de log automaticamente, nos dois lados. Cada linha tem:

```
instante | direcao | tipo | categoria | bytes_total | pacote | total_pacotes | crc_payload | obs
```

- `instante`: `DD/MM/AAAA HH:MM:SS.mmm`
- `direcao`: `envio` ou `receb`
- `tipo`: nome do tipo de mensagem do protocolo (`DATA`, `DATA_ACK`,
  `DATA_CRC_ERROR`, `HELLO`, `FILE_END`, ...)
- `categoria`: classificação pedida no enunciado - `DADOS` / `OK` / `ERRO`
  / `CTRL` (mensagens de handshake/controle, que não são nem dado nem
  confirmação nem erro)
- `bytes_total`: tamanho total do pacote no fio (head + payload + EOP)
- `pacote` / `total_pacotes`: só preenchidos para pacotes de dados (`DATA`
  e `DATA_CRC_ERROR`) - número do pacote (1-based) e total de pacotes do
  arquivo
- `crc_payload`: CRC-16 do payload em hexadecimal (só para pacotes de
  dados)
- `obs`: `RETX` quando é uma retransmissão, `CRC_INVALIDO` quando o pacote
  recebido tinha CRC errado, `FALHA_CRC_INJETADA_DE_PROPOSITO` quando foi
  o próprio código que corrompeu o pacote de propósito (cenário de teste)

Os logs ficam em `logs/`, um arquivo por execução (nome
`servidor_<cenário>_<data_hora>.txt` / `cliente_<cenário>_<data_hora>.txt`),
para facilitar achar o log certo na hora da correção.

**4) Cenários de falha proposital**, para gerar log em cada situação
pedida. Implementado como uma flag `--falha` no `servidor.py`:

| `--falha`  | O que faz                                                                 |
|------------|----------------------------------------------------------------------------|
| `nenhuma`  | transmissão normal (default)                                              |
| `ordem`    | manda o 1º pacote do 1º arquivo com o **SEQ trocado** de propósito (fora de ordem) |
| `crc`      | corrompe o **payload no fio** do 1º pacote (o CRC no head continua sendo o do dado original, então a corrupção é detectada) |
| `fisica`   | (no modo sem hardware) simula um corte de fio de alguns segundos logo no início da transmissão |

Em **todos** os casos a falha só acontece na 1ª tentativa de envio daquele
pacote específico - as retransmissões usam sempre o pacote certo - e a
transmissão sempre termina com sucesso, graças ao mecanismo de
retransmissão que já existia desde o Projeto 3 (mais o aviso de CRC novo
do item 2).

Com Arduino de verdade, o cenário "interrupção física" é feito manualmente
(desconectando e reconectando o jumper durante a transmissão, como pedido
no enunciado) - o protocolo já é robusto a isso desde o Projeto 3, não
precisa de nenhuma flag.

## Como o código está organizado

```
servidor.py / cliente.py   <- aplicação (o que o enunciado pede), agora com
                               --falha / --cenario e Logger integrado
transporte.py                <- envio confiável (ACK, timeout, retransmissão,
                                 pause/resume/abort, handshake com retentativa)
                                 + NOVO: detecção de CRC inválido, aviso
                                 automático (TYPE_DATA_CRC_ERROR) e log de
                                 cada pacote enviado/recebido
protocolo.py                 <- formato do datagrama (HEAD 12B + PAYLOAD
                                 até 100B + EOP 4B), CRC-16 (já existia) e o
                                 NOVO tipo TYPE_DATA_CRC_ERROR
log.py                       <- NOVO: gera o arquivo .txt de log
enlace.py / enlaceTx.py /
enlaceRx.py / interfaceFisica.py  <- camada de enlace/física (sem mudanças)
teclado.py                    <- leitor de teclado não-bloqueante (pause/resume/abort)
arquivos_servidor/            <- arquivos de exemplo oferecidos pelo servidor
arquivos_cliente/             <- onde os arquivos baixados são salvos
logs/                         <- logs gerados a cada execução
teste_sem_hardware/           <- roda os 4 cenários sem precisar de Arduino
  interfaceFisica.py            (mock da porta serial, com
                                  simularQuedaDeFio() para o cenário "fisica")
  executar_demo_local.py        (roda os 4 cenários e confere que todos
                                  terminam com sucesso + integridade dos
                                  arquivos - já testado, ver abaixo)
```

## Como rodar com os Arduinos (uso real)

1. Ligue os dois Arduinos ao PC (ou um Arduino em cada PC), com o mesmo
   firmware de ponte serial de sempre.
2. Descubra a porta de cada um: `python -m serial.tools.list_ports`
3. Rode o servidor (a pasta `arquivos_servidor/` já vem com alguns
   arquivos de exemplo - troque pelos que quiser oferecer):
   ```
   python servidor.py COM3
   ```
   Para demonstrar um cenário específico:
   ```
   python servidor.py COM3 --falha ordem
   python servidor.py COM3 --falha crc
   python servidor.py COM3 --falha nenhuma
   ```
   (`--falha fisica` não precisa de flag - é feito desconectando/
   reconectando o jumper durante a transmissão.)
4. Em outro terminal (ou outro PC), rode o cliente:
   ```
   python cliente.py COM4
   ```
5. Escolha os arquivos no terminal do cliente. Durante a transmissão,
   `p` / `r` / `a` pausam / retomam / abortam.
6. Ao final, confira os logs em `logs/servidor_*.txt` e `logs/cliente_*.txt`
   - uma linha por pacote enviado/recebido, incluindo os avisos de erro de
   CRC quando acontecerem.

## Como testar sem hardware (já validado)

Não precisa de Arduino nem de `socat` - o mock em `teste_sem_hardware/`
já simula os dois lados ligados por jumper, incluindo a queda de fio:

```bash
cd teste_sem_hardware
python3 executar_demo_local.py
```

Isso roda os 4 cenários exigidos no item 4 do enunciado (sem
intercorrência / erro de ordem / erro de CRC / interrupção física),
usando os arquivos `dados.bin` e `poema.txt` de exemplo, gera os 8 logs de
verdade em `logs/` (servidor + cliente de cada cenário) e no final confere
que:

- os 4 cenários terminaram com sucesso;
- os arquivos recebidos pelo cliente batem **byte a byte** com os
  originais do servidor.

Essa é exatamente a validação que já foi feita ao preparar esta entrega -
os 4 cenários passaram e a integridade dos arquivos foi confirmada. Vale a
pena rodar de novo antes de apresentar para o professor, para já deixar
logs "fresquinhos" prontos na pasta `logs/`.

### O que aparece no log de cada cenário (resumindo o que foi conferido)

- **`--falha ordem`**: o servidor manda o pacote de seq 0 só que com seq=1
  no head; o cliente recebe seq 1 enquanto esperava seq 0, **não confirma**
  (log mostra o `DATA` chegando mas sem `DATA_ACK` em seguida); o servidor,
  sem receber o ACK esperado, retransmite (log mostra o mesmo pacote de
  novo, agora com `obs=RETX` e o seq certo); o cliente aceita e a
  transmissão segue normalmente até o fim.
- **`--falha crc`**: o servidor manda o 1º pacote com o payload corrompido
  no fio (`obs=FALHA_CRC_INJETADA_DE_PROPOSITO`); o cliente detecta que o
  CRC não bate (`obs=CRC_INVALIDO`) e manda de volta um
  `DATA_CRC_ERROR`; o servidor recebe esse aviso e retransmite
  **imediatamente** o mesmo pacote, agora correto; a transmissão segue e
  termina com sucesso.
- **`--falha fisica`**: o servidor "corta o fio" por alguns segundos logo
  no início; várias tentativas de envio do mesmo pacote aparecem no log
  sem receber ACK (`obs=RETX` repetido); quando o fio "volta", a próxima
  retransmissão chega ao cliente normalmente e a transmissão continua de
  onde parou.
- **`--falha nenhuma`**: transmissão direta, sem retransmissões nem
  avisos de erro.
