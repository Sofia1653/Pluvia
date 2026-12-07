# Firmware: tarefas FreeRTOS e indicador de nível

O firmware (`esp32-esp8266/src/main.cpp`) cria quatro tarefas FreeRTOS no `setup()` e encerra o `loop()` do
Arduino com `vTaskDelete`. Todas ficam no núcleo 1; o núcleo 0 fica com a pilha Wi-Fi do ESP-IDF.

| Tarefa | Prioridade | Pilha | Período | Função |
|---|---|---|---|---|
| `ultrassom` | 3 | 3 KB | 2 s (`vTaskDelayUntil`) | Mede a distância, calcula o nível e envia a leitura para a fila |
| `rede` | 2 | 6 KB | 10 ms | Reconecta Wi-Fi (30 s) e MQTT (3 s), chama `mqtt.loop()` e publica as leituras da fila |
| `camera` | 1 | 4 KB | 10 s (`vTaskDelayUntil`) | Captura e publica o JPEG em blocos de 1 KB |
| `led` | 1 | 2 KB | 125 ms | Mostra o estado no LED da placa |

## Comunicação entre tarefas

- `filaLeituras` (8 posições de `float`): a tarefa do ultrassom não usa o cliente MQTT, só envia a distância para a
  fila. Com a fila cheia, a leitura mais antiga é trocada pela nova. Sem conexão, a fila é esvaziada, porque o
  horário gravado no banco é o da recepção e leituras antigas chegariam com horário errado.
- `mutexMqtt`: o `PubSubClient` não pode ser usado por duas tarefas ao mesmo tempo. As tarefas de rede e de câmera
  pegam o mutex antes de usar o cliente; a câmera desiste da foto se esperar mais de 5 s.
- `nivelAtual` e `mqttConectado`: estado compartilhado (`volatile`) lido pela tarefa do LED.

Com período fixo e prioridade maior, a leitura do ultrassom não atrasa enquanto uma foto está sendo enviada ou
enquanto o MQTT tenta reconectar, o que acontecia no `loop()` único da versão anterior.

## Indicador de nível

O kit do grupo não tem LED RGB, então o indicador usa o **LED vermelho da própria placa** (GPIO33, no verso da
ESP32-CAM, aceso em nível baixo). O nível segue a mesma regra do dashboard: altura de montagem de 30 cm e limites de
25%, 50% e 75% dessa altura (`ALTURA_MONTAGEM_CM` e `LIMITE_*` no início do arquivo).

| LED da placa | Estado |
|---|---|
| Duas piscadas curtas a cada 2 s | Sem conexão com o broker |
| Aceso fixo | Normal |
| Pisca lento (1 s) | Atenção |
| Pisca médio (250 ms) | Alerta |
| Pisca rápido (125 ms) | Crítico |
| Apagado | Ultrassom sem leitura válida |

### LED RGB externo (opcional)

O código também aciona um LED RGB externo se `USAR_LED_RGB` for `true`: R no GPIO13, G no GPIO12 e B no GPIO2, cada um
com resistor de 220 Ω, catodo comum no GND. São os únicos GPIOs livres com a câmera e o ultrassom. O GPIO12 precisa
estar em nível baixo no boot (define a tensão da flash), por isso o LED precisa ser de catodo comum. Cores: verde
normal, amarelo atenção, vermelho alerta, vermelho piscando crítico, magenta sem leitura e azul piscando sem broker.

## Limitações

- Os limites de nível ficam fixos no firmware; mudar a configuração do dashboard não altera o LED.
- O envio de uma foto segura o mutex por algumas centenas de milissegundos; as leituras ficam na fila nesse tempo
  e são publicadas logo depois.
