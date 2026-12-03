# Auditoria do checklist - embarcados

Data da revisão: 03/12/2026

## Itens atendidos ou com evidência no repositório

- Firmware para AI Thinker ESP32-CAM com OV2640 e sensor HC-SR04.
- Leitura do ultrassom a cada 2 s e fotografia JPEG QVGA a cada 10 s.
- Publicação MQTT em tópicos separados para leitura e câmera.
- Coletor MQTT com validação de payload, persistência em CSV/JPEG e gravação opcional no PostgreSQL.
- Cálculo de nivel_agua_cm a partir da altura de montagem.
- Reconexão do firmware ao Wi-Fi e ao broker, com descarte de leituras inválidas.
- Testes automatizados do coletor para payload inválido e imagem inválida.
- Guia de montagem com a causa e a correção dos problemas de brownout, microSD e GPIO14/GPIO15.
- A equipe informou que o firmware foi testado com a ESP e que a integração com o banco foi testada.
- O identificador foi normalizado como sensor01 no payload do firmware e no tópico MQTT.

## Pendências para a entrega de embarcados

1. Entregar o relatório CSBC/ABNT2 em PDF dentro de docs/.
2. Incluir referências e a declaração de uso de IA exigida pela disciplina.
3. Incluir no relatório evidências dos testes de bancada: fotos, captura do monitor serial, mensagem MQTT e registro no banco.
4. Confirmar no dia da entrega a demonstração ponta a ponta: ESP -> MQTT -> coletor -> banco -> dashboard.
5. Se a demonstração exigir o campo unidade_id, finalizar a tabela de sensores e a associação do sensor01 à unidade do banco.
6. IPv6 não foi implementado; a rede e o broker usam IPv4. Registrar como limitação ou implementar somente se houver tempo para testar na infraestrutura da apresentação.
7. O firmware usa Arduino sobre o FreeRTOS interno do ESP32, mas não possui tarefas FreeRTOS explícitas. Confirmar se a disciplina exige uso direto de tasks.
8. Se for critério de avaliação, complementar o divisor de tensão do ECHO com resistor de 2 kOhm para formar o divisor 5 V -> 3,3 V; o guia registra essa melhoria como pendente.
9. Aplicar o template oficial CSBC/ABNT2, caso a turma tenha fornecido um arquivo específico; o PDF atual é uma versão própria compatível em conteúdo, mas não substitui um template oficial.

## Observação

O relatório registra como resultado somente os testes informados pela equipe e os testes automatizados presentes no repositório. Onde não há evidência versionada, o texto recomenda anexar a captura correspondente antes do envio final.

