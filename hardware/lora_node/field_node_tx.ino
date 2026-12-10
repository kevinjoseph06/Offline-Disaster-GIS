// ESP32 + SX1276/SX1278 LoRa Field Node Transmitter (433/868 MHz)
// Transmits compact Offline Disaster GIS packets (< 64 bytes) to gateway_rx.ino.
// Uses ESP32 Preferences to persist an incrementing bootEpoch across reboots (<epoch>:<seq>).
// Library required: sandeepmistry/LoRa (Arduino Library Manager)

#include <SPI.h>
#include <LoRa.h>
#include <Preferences.h>

// Adjust pins to match your ESP32 + LoRa board (e.g., TTGO / Heltec / AI-Thinker)
#define LORA_SCK   18
#define LORA_MISO  19
#define LORA_MOSI  23
#define LORA_SS     5
#define LORA_RST   14
#define LORA_DIO0  26

// Use 433E6 (SX1278) or 868E6/865E6 (SX1276 IN-865) matching your modules
#define LORA_FREQ 433E6

const char* NODE_ID = "LORA-01";
Preferences prefs;
unsigned long bootEpoch = 1;
unsigned long seqCounter = 1;
unsigned long lastSendMs = 0;
const unsigned long INTERVAL_MS = 15000;

void setup() {
  Serial.begin(115200);

  prefs.begin("disaster-lora", false);
  bootEpoch = prefs.getULong("boot_epoch", 0) + 1;
  prefs.putULong("boot_epoch", bootEpoch);
  prefs.end();

  SPI.begin(LORA_SCK, LORA_MISO, LORA_MOSI, LORA_SS);
  LoRa.setPins(LORA_SS, LORA_RST, LORA_DIO0);

  if (!LoRa.begin(LORA_FREQ)) {
    Serial.println("LoRa init failed!");
    while (true) { delay(1000); }
  }

  LoRa.setSpreadingFactor(10);
  LoRa.setSignalBandwidth(125E3);
  LoRa.enableCrc();
  Serial.print("Field Node TX ready (bootEpoch=");
  Serial.print(bootEpoch);
  Serial.println("). Send custom packet via Serial or wait for periodic test packet.");
}

void sendCompactPacket(const String& payload) {
  LoRa.beginPacket();
  LoRa.print(payload);
  LoRa.endPacket();
  Serial.print("TX [");
  Serial.print(payload.length());
  Serial.print("B]: ");
  Serial.println(payload);
}

void loop() {
  // Forward any line typed into Serial Monitor over LoRa
  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd.length() > 0) {
      sendCompactPacket(cmd);
    }
  }

  // Periodic demo telemetry beacon (Kalpetta-Meppadi landslide sample with bootEpoch:seq)
  if (millis() - lastSendMs >= INTERVAL_MS) {
    lastSendMs = millis();
    String pkt = String("H|") + NODE_ID + "|" + String(bootEpoch) + ":" + String(seqCounter++) + "|11.5822,76.1049|LS|C|0.92|1|Mudslide";
    sendCompactPacket(pkt);
  }
}
