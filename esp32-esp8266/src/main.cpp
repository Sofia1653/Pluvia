#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include "esp_camera.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

// AI Thinker ESP32-CAM, sem cartao microSD (GPIO14 e GPIO15 livres).
constexpr int TRIG_PIN = 14;
constexpr int ECHO_PIN = 15;

// Indicador de nivel: LED vermelho da propria placa (GPIO33, no verso, aceso em nivel baixo).
constexpr int LED_PLACA = 33;

// LED RGB externo opcional. GPIO13, GPIO12 e GPIO2 sao os unicos livres com camera e
// ultrassom; GPIO12 precisa estar em nivel baixo no boot, entao use LED de catodo comum.
constexpr bool USAR_LED_RGB = false;
constexpr int LED_R = 13;
constexpr int LED_G = 12;
constexpr int LED_B = 2;

// Mesmos padroes do dashboard: altura de montagem e limites em % dessa altura.
constexpr float ALTURA_MONTAGEM_CM = 30.0f;
constexpr float LIMITE_ATENCAO = 0.25f;
constexpr float LIMITE_ALERTA = 0.50f;
constexpr float LIMITE_CRITICO = 0.75f;

constexpr TickType_t PERIODO_LEITURA = pdMS_TO_TICKS(2000);
constexpr TickType_t PERIODO_FOTO = pdMS_TO_TICKS(10000);
constexpr TickType_t PERIODO_LED = pdMS_TO_TICKS(125);  // 16 passos = ciclo de 2 s

// Padroes do LED da placa: cada bit e um passo de 125 ms (bit 15 primeiro).
constexpr uint16_t PADRAO_SEM_BROKER = 0xA000;   // duas piscadas curtas a cada 2 s
constexpr uint16_t PADRAO_SEM_LEITURA = 0x0000;  // apagado
constexpr uint16_t PADRAO_NIVEL[] = {
    0xFFFF,  // normal: aceso fixo
    0xFF00,  // atencao: pisca lento (1 s)
    0xCCCC,  // alerta: pisca medio (250 ms)
    0xAAAA,  // critico: pisca rapido (125 ms)
};
const char* TOPICO = "pluvia/sensor01/leituras";
const char* TOPICO_CAMERA = "pluvia/sensor01/camera";

WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
bool cameraPronta = false;

// Comunicacao entre tarefas.
QueueHandle_t filaLeituras;     // distancias validas, da tarefa do ultrassom para a de rede
SemaphoreHandle_t mutexMqtt;    // o PubSubClient nao e seguro para uso simultaneo
volatile int nivelAtual = -1;   // -1 sem leitura valida; 0 normal a 3 critico
volatile bool mqttConectado = false;

enum Nivel { NORMAL = 0, ATENCAO = 1, ALERTA = 2, CRITICO = 3 };

bool iniciarCamera() {
    camera_config_t config = {};
    config.ledc_channel = LEDC_CHANNEL_0;
    config.ledc_timer = LEDC_TIMER_0;
    config.pin_d0 = 5;
    config.pin_d1 = 18;
    config.pin_d2 = 19;
    config.pin_d3 = 21;
    config.pin_d4 = 36;
    config.pin_d5 = 39;
    config.pin_d6 = 34;
    config.pin_d7 = 35;
    config.pin_xclk = 0;
    config.pin_pclk = 22;
    config.pin_vsync = 25;
    config.pin_href = 23;
    config.pin_sccb_sda = 26;
    config.pin_sccb_scl = 27;
    config.pin_pwdn = 32;
    config.pin_reset = -1;
    config.xclk_freq_hz = 20000000;
    config.pixel_format = PIXFORMAT_JPEG;
    config.frame_size = FRAMESIZE_QVGA;
    config.jpeg_quality = 15;
    config.fb_count = 1;
    config.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
    esp_err_t erro = esp_camera_init(&config);
    if (erro != ESP_OK) {
        Serial.printf("Falha na camera: 0x%x. Ultrassom continuara ativo.\n", erro);
        return false;
    }
    Serial.println("Camera pronta: JPEG 320x240.");
    return true;
}

float medirDistancia() {
    digitalWrite(TRIG_PIN, LOW);
    delayMicroseconds(3);
    digitalWrite(TRIG_PIN, HIGH);
    delayMicroseconds(10);
    digitalWrite(TRIG_PIN, LOW);
    unsigned long duracao = pulseIn(ECHO_PIN, HIGH, 30000);
    float distancia = duracao * 0.0343f / 2.0f;
    return duracao && distancia >= 2 && distancia <= 400 ? distancia : -1;
}

int calcularNivel(float distancia) {
    float fracao = (ALTURA_MONTAGEM_CM - distancia) / ALTURA_MONTAGEM_CM;
    if (fracao >= LIMITE_CRITICO) return CRITICO;
    if (fracao >= LIMITE_ALERTA) return ALERTA;
    if (fracao >= LIMITE_ATENCAO) return ATENCAO;
    return NORMAL;
}

void enviarFoto() {
    // A camera guarda a foto tirada logo depois da anterior (10 s atras).
    // Descartamos essa foto atrasada e capturamos uma nova.
    camera_fb_t* velha = esp_camera_fb_get();
    if (velha) esp_camera_fb_return(velha);

    camera_fb_t* foto = esp_camera_fb_get();
    if (!foto) {
        Serial.println("Falha ao capturar foto.");
        return;
    }
    // Transmissao em blocos sem reservar um buffer MQTT do tamanho da imagem.
    bool enviado = mqtt.beginPublish(TOPICO_CAMERA, foto->len, false);
    if (enviado) {
        size_t total = 0;
        while (total < foto->len) {
            size_t bloco = foto->len - total;
            if (bloco > 1024) bloco = 1024;
            size_t escritos = mqtt.write(foto->buf + total, bloco);
            if (escritos == 0) break;
            total += escritos;
            taskYIELD();
        }
        enviado = total == foto->len && mqtt.endPublish();
        // Um pacote incompleto exige fechar a conexao antes de enviar outro.
        if (!enviado) wifiClient.stop();
    }
    Serial.printf("Foto: %u bytes, %s\n", (unsigned)foto->len,
                  enviado ? "publicada" : "falha no envio");
    esp_camera_fb_return(foto);
}

void definirCor(bool r, bool g, bool b) {
    digitalWrite(LED_R, r);
    digitalWrite(LED_G, g);
    digitalWrite(LED_B, b);
}

// Tarefa de maior prioridade: mede a cada 2 s com periodo fixo (vTaskDelayUntil),
// sem depender do estado da rede, e entrega a leitura para a tarefa de rede pela fila.
void tarefaUltrassom(void*) {
    TickType_t proximo = xTaskGetTickCount();
    for (;;) {
        float distancia = medirDistancia();
        if (distancia >= 0) {
            nivelAtual = calcularNivel(distancia);
            if (xQueueSend(filaLeituras, &distancia, 0) != pdTRUE) {
                float descartada;
                xQueueReceive(filaLeituras, &descartada, 0);  // fila cheia: troca a mais antiga
                xQueueSend(filaLeituras, &distancia, 0);
            }
        } else {
            nivelAtual = -1;
            Serial.println("Ultrassom sem leitura valida: confira TRIG14/ECHO15 e alimentacao.");
        }
        vTaskDelayUntil(&proximo, PERIODO_LEITURA);
    }
}

// Mantem Wi-Fi e MQTT conectados e publica as leituras que chegam pela fila.
void tarefaRede(void*) {
    bool wifiEstavaConectado = false;
    bool mqttTentado = false;
    TickType_t tentativaWiFi = xTaskGetTickCount();
    TickType_t tentativaMQTT = 0;
    for (;;) {
        TickType_t agora = xTaskGetTickCount();
        if (WiFi.status() != WL_CONNECTED) {
            mqttConectado = false;
            xQueueReset(filaLeituras);  // horario e o da recepcao: nao enviar leituras antigas
            if (wifiEstavaConectado) {
                wifiEstavaConectado = false;
                mqttTentado = false;
                wifiClient.stop();
                tentativaWiFi = agora;
                Serial.println("Wi-Fi perdido; aguardando reconexao automatica.");
            }
            // Sem rede, tenta a cada 30 s: procurar rede sem parar esquenta a placa.
            if (agora - tentativaWiFi >= pdMS_TO_TICKS(30000)) {
                tentativaWiFi = agora;
                Serial.println("Wi-Fi desconectado. Tentando novamente.");
                WiFi.reconnect();
            }
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
        if (!wifiEstavaConectado) {
            wifiEstavaConectado = true;
            mqttTentado = false;
            Serial.println("Wi-Fi conectado.");
        }

        xSemaphoreTake(mutexMqtt, portMAX_DELAY);
        if (!mqtt.connected()) {
            mqttConectado = false;
            xQueueReset(filaLeituras);
            if (!mqttTentado || agora - tentativaMQTT >= pdMS_TO_TICKS(3000)) {
                mqttTentado = true;
                tentativaMQTT = agora;
                String id = "PluviaESP32-" + String((uint32_t)ESP.getEfuseMac(), HEX);
                Serial.print("IP da placa: ");
                Serial.println(WiFi.localIP());
                Serial.printf("Conectando ao MQTT %s:%d...\n", MQTT_BROKER, MQTT_PORT);
                if (mqtt.connect(id.c_str())) Serial.println("MQTT conectado.");
                else Serial.printf("Falha MQTT: estado %d\n", mqtt.state());
            }
        } else {
            mqttConectado = true;
            mqtt.loop();
            float distancia;
            while (xQueueReceive(filaLeituras, &distancia, 0) == pdTRUE) {
                char mensagem[160];
                snprintf(mensagem, sizeof(mensagem),
                         "{\"sensor_id\":\"sensor01\",\"distancia_cm\":%.2f}", distancia);
                bool enviado = mqtt.publish(TOPICO, mensagem);
                Serial.printf("%s - %s\n", mensagem, enviado ? "publicado" : "falha MQTT");
            }
        }
        xSemaphoreGive(mutexMqtt);
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

// Captura e publica uma foto a cada 10 s, compartilhando o cliente MQTT pelo mutex.
void tarefaCamera(void*) {
    TickType_t proximo = xTaskGetTickCount();
    for (;;) {
        vTaskDelayUntil(&proximo, PERIODO_FOTO);
        if (!mqttConectado) continue;
        if (xSemaphoreTake(mutexMqtt, pdMS_TO_TICKS(5000)) == pdTRUE) {
            if (mqtt.connected()) enviarFoto();
            xSemaphoreGive(mutexMqtt);
        }
    }
}

// Indicador local. LED da placa: aceso fixo normal, pisca lento atencao, pisca medio alerta,
// pisca rapido critico, apagado sem leitura valida e duas piscadas curtas sem broker.
// LED RGB opcional: verde, amarelo, vermelho, vermelho piscando, magenta e azul piscando.
void tarefaLed(void*) {
    uint8_t passo = 0;
    for (;;) {
        int nivel = nivelAtual;
        bool conectado = mqttConectado;
        uint16_t padrao = !conectado ? PADRAO_SEM_BROKER
                        : nivel < 0  ? PADRAO_SEM_LEITURA
                                     : PADRAO_NIVEL[nivel];
        bool aceso = padrao & (0x8000 >> passo);
        digitalWrite(LED_PLACA, aceso ? LOW : HIGH);  // LED da placa acende em nivel baixo
        if (USAR_LED_RGB) {
            if (!conectado) definirCor(false, false, aceso);
            else if (nivel < 0) definirCor(true, false, true);
            else if (nivel == NORMAL) definirCor(false, true, false);
            else if (nivel == ATENCAO) definirCor(true, true, false);
            else if (nivel == ALERTA) definirCor(true, false, false);
            else definirCor(aceso, false, false);
        }
        passo = (passo + 1) % 16;
        vTaskDelay(PERIODO_LED);
    }
}

void setup() {
    Serial.begin(9600);
    // Reduz o aquecimento: 160 MHz sobra para ler o sensor e enviar fotos.
    setCpuFrequencyMhz(160);
    pinMode(TRIG_PIN, OUTPUT);
    pinMode(ECHO_PIN, INPUT);
    digitalWrite(TRIG_PIN, LOW);
    pinMode(LED_PLACA, OUTPUT);
    digitalWrite(LED_PLACA, HIGH);
    if (USAR_LED_RGB) {
        pinMode(LED_R, OUTPUT);
        pinMode(LED_G, OUTPUT);
        pinMode(LED_B, OUTPUT);
        definirCor(false, false, false);
    }
    cameraPronta = iniciarCamera();
    mqtt.setServer(MQTT_BROKER, MQTT_PORT);
    mqtt.setBufferSize(256);
    mqtt.setSocketTimeout(3);
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    // Economia de energia do radio entre os envios (menos calor).
    WiFi.setSleep(true);
    WiFi.begin(WIFI_SSID, WIFI_SENHA);
    Serial.println("Conectando ao Wi-Fi. Confira include/secrets.h.");

    filaLeituras = xQueueCreate(8, sizeof(float));
    mutexMqtt = xSemaphoreCreateMutex();
    // Todas no nucleo 1; o nucleo 0 fica com a pilha Wi-Fi do ESP-IDF.
    xTaskCreatePinnedToCore(tarefaUltrassom, "ultrassom", 3072, nullptr, 3, nullptr, 1);
    xTaskCreatePinnedToCore(tarefaRede, "rede", 6144, nullptr, 2, nullptr, 1);
    if (cameraPronta) xTaskCreatePinnedToCore(tarefaCamera, "camera", 4096, nullptr, 1, nullptr, 1);
    xTaskCreatePinnedToCore(tarefaLed, "led", 2048, nullptr, 1, nullptr, 1);
    Serial.println("Tarefas FreeRTOS criadas: ultrassom, rede, camera e led.");
}

void loop() {
    // Todo o trabalho acontece nas tarefas FreeRTOS criadas no setup().
    vTaskDelete(nullptr);
}
