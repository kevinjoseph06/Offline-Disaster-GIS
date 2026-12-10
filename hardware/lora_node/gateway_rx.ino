// ESP32 + SX1276/SX1278 LoRa USB Gateway Receiver
// Receives compact LoRa packets and forwards them over USB Serial to backend/lora_serial.py
// Output format: PKT:<payload>|RSSI:<int>|SNR:<float>

#include <SPI.h>
#include <LoRa.h>

#define LORA_SCK   18
#define LORA_MISO  19
#define LORA_MOSI  23
#define LORA_SS     5
#define LORA_RST   14
#define LORA_DIO0  26

#define LORA_FREQ 433E6

void setup() {
  Serial.begin(115200);
  SPI.begin(LORA_SCK, LORA_MISO, LORA_MOSI, LORA_SS);
  LoRa.setPins(LORA_SS, LORA_RST, LORA_DIO0);

  if (!LoRa.begin(LORA_FREQ)) {
    Serial.println("LoRa Gateway init failed!");
    while (true) { delay(1000); }
  }

  LoRa.setSpreadingFactor(10);
  LoRa.setSignalBandwidth(125E3);
  LoRa.enableCrc();
  Serial.println("LoRa USB Gateway RX ready.");
}

void loop() {
  int packetSize = LoRa.parsePacket();
  if (packetSize > 0) {
    String payload = "";
    while (LoRa.available()) {
      payload += (char)LoRa.read();
    }
    payload.trim();
    if (payload.length() > 0) {
      int rssi = LoRa.packetRssi();
      float snr = LoRa.packetSnr();
      Serial.print("PKT:");
      Serial.print(payload);
      Serial.print("|RSSI:");
      Serial.print(rssi);
      Serial.print("|SNR:");
      Serial.println(snr, 2);
    }
  }
}
