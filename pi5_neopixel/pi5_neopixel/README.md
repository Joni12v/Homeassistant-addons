# Pi5 NeoPixel

Direkte Steuerung von WS2812 RGB-LEDs am
Raspberry Pi 5 unter Home Assistant OS.

## Funktionen

- Einzelsteuerung der LEDs
- RGB-Farbauswahl
- Helligkeitsregelung
- Ein- und Ausschalten
- MQTT Auto Discovery
- Home Assistant Automatisierungen
- Konfigurierbare LED-Anzahl
- Kein ESP32 erforderlich

## Voraussetzungen

- Raspberry Pi 5
- Home Assistant OS
- Aktivierte SPI-Schnittstelle
- Mosquitto MQTT Broker
- WS2812 LEDs

## Anschluss

GPIO 10 (Pin 19): Datensignal
GND (Pin 6): Gemeinsame Masse
5 V: Externe LED-Stromversorgung

Ein geeigneter 3,3-V-auf-5-V-Pegelwandler
wird empfohlen.

## Konfiguration

led_count: Anzahl der angeschlossenen LEDs
Standard: 3

## Technische Daten

SPI: /dev/spidev0.0
Treiber: Pi5Neo 1.1.0
Kommunikation: MQTT
Architektur: aarch64

## Entwicklungsstand

Hardware-Farbtest erfolgreich.
Dauerhafte MQTT-Integration in Entwicklung.
