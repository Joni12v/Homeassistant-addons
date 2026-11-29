# Pironman 5 OLED · Version 2.3.1

OLED-Anzeige für das SunFounder Pironman 5 auf Raspberry Pi 5 mit Home Assistant OS.
Zwei konfigurierbare Displaylayouts, Weboberfläche in Home Assistant, MQTT-Steuerung und anlernbare IR-Tasten.

## Öffnen und bedienen

Unter **Einstellungen → Apps → Pironman 5 OLED → Weboberfläche öffnen** die Oberfläche öffnen.
Optional „In der Seitenleiste anzeigen“ einschalten.

1. Unter „Layout“ entweder „Vier frei belegbare Zeilen“ oder „Systemübersicht mit Balken“ wählen. Für die Zeilen bzw. Datenfelder eine Quelle wählen. Bei Home-Assistant-Entitäten die Suchliste nach Name oder ID filtern, optional den Entitätstyp eingrenzen und einen Treffer anklicken.
2. Optional eine kurze Beschriftung eintragen. Im Attribut-Auswahlfeld stehen die verfügbaren Attribute mit aktuellen Werten. Unter „Werteformatierung & Ersatztext“ Nachkommastellen, Einheit, Faktor und Ersatztext festlegen.
3. „Speichern & anzeigen“ anklicken. Kein Add-on-Neustart nötig.

Die Live-Anzeige zeigt den zuletzt an den OLED-Treiber übergebenen Inhalt. In der Systemübersicht wird dasselbe Pixelbild wie auf dem OLED verwendet. In der Vier-Zeilen-Ansicht ist die Textvorschau nicht pixelgenau. Eine Vorschau bestätigt nicht den sichtbaren Zustand der physischen Hardware.
Die Konfiguration liegt dauerhaft unter `/data/display.json` und ist Bestandteil der normalen Add-on-Sicherung.

## Zeilenquellen

| Quelle | Eingabe | Optionales Attribut |
|---|---|---|
| Freier Text | Eigener Text | wird ignoriert |
| Home-Assistant-Entität | Entitäts-ID über die Suchliste auswählen | Attributname, z. B. `temperature` |
| MQTT-Thema | Exaktes Thema, z. B. `haus/aussen/temperatur` | JSON-Pfad, z. B. `sensor.temperature` |
| CPU-Temperatur | Keine Eingabe nötig | wird ignoriert |
| Uhrzeit / Datum | `%H:%M:%S`, `%d.%m.%Y` oder leer | wird ignoriert |

Bei Entitäten wird ohne Attribut der Zustand mit Einheit angezeigt. Fehlende Werte, `unknown`, `unavailable`, API-Ausfälle und nicht lesbare Attribute werden durch den einstellbaren Ersatztext dargestellt (standardmäßig „—“); sie werden nicht als Null ausgegeben. Die Statusanzeige kennzeichnet einen API-Ausfall zusätzlich. MQTT-Werte bleiben bis zur nächsten Nachricht erhalten; es gibt keine automatische Ablaufzeit. Für zeitkritische Werte einen Zeitstempel im Text mitsenden.

Im Layout „Vier frei belegbare Zeilen“ stellt das 128 × 64 Pixel große OLED vier Zeilen dar. Die Systemübersicht nutzt eine eigene Aufteilung mit Balken und Datenfeldern. Lange Texte werden abgeschnitten; es gibt kein Laufschriftverhalten. Kurze Beschriftungen verwenden. Die unterstützten Zeichen hängen von der Standardschrift der Displaybibliothek ab.

## Werteformatierung

Der Zahlenwert wird zuerst mit dem Faktor multipliziert und anschließend auf 0–6 Nachkommastellen gerundet. „Automatisch“ erhält die ursprüngliche Darstellung, sofern der Faktor 1 ist. Eine eigene Einheit überschreibt die Beschriftung; sie rechnet den Wert nicht automatisch um. Beispiel: W → kW mit Faktor `0.001`, Einheit `kW` und 2 Nachkommastellen. Nicht numerische Zustände werden weiterhin als Text angezeigt. Der Ersatztext wird nicht skaliert und erhält keine Einheit.

## Steuerelemente direkt in Home Assistant

Das Add-on legt per MQTT Discovery ein Gerät **Pironman 5 OLED** mit vier Display-Steuerelementen und einer IR-Ereignisentität an:

- **Display**: Ein/Aus-Schalter.
- **Helligkeit**: Schieberegler 0–255 für den OLED-Kontrast.
- **Ausrichtung**: Auswahl „Normal“ oder „180 Grad“.
- **Nachricht**: Textfeld, maximal 120 Zeichen. Ein nicht leerer Text ersetzt im Vier-Zeilen-Layout die vierte Zeile und in der Systemübersicht die sichtbare Text-/Lüfterzeile. Ist diese ausgeblendet, bleibt auch die Nachricht unsichtbar. Zum Wiederherstellen des normalen Inhalts die Nachricht leeren.

Zusätzlich: **IR-Tastendruck** als Ereignisentität; angelernte Tasten werden als Geräteauslöser veröffentlicht (siehe IR-Abschnitt).

Zu finden unter **Einstellungen → Geräte & Dienste → MQTT → Geräte → Pironman 5 OLED**. Die tatsächlichen Entity-IDs vergibt Home Assistant; sie können dort geändert werden. Die Entitäten können über den normalen Dashboard-Editor als Karten hinzugefügt und in Automationen verwendet werden. Die Zeilenquellen werden in der Add-on-Weboberfläche ausgewählt.

## MQTT

Der Broker wird automatisch vom Supervisor bezogen. Keine Zugangsdaten in der Oberfläche eintragen. Voraussetzung: laufender MQTT-Dienst (z. B. Mosquitto) und eingerichtete MQTT-Integration in Home Assistant.

| Thema | Richtung | Inhalt |
|---|---|---|
| `pironman_oled/status` | Add-on → Broker | `online` / `offline`, retained und Last Will |
| `pironman_oled/display/set` | Broker → Add-on | `ON` / `OFF` |
| `pironman_oled/brightness/set` | Broker → Add-on | Zahl 0–255 |
| `pironman_oled/rotation/set` | Broker → Add-on | `Normal` / `180 Grad` |
| `pironman_oled/message/set` | Broker → Add-on | Text; leere Nachricht hebt Überschreibung auf |
| `pironman_oled/<display/brightness/rotation/message>/state` | Add-on → Broker | Bestätigter Zustand, retained |

Steuerbefehle mit `retain: false` senden. Retained Steuerbefehle werden absichtlich ignoriert, damit ein alter Befehl nach einem Neustart keine aktuellen Einstellungen überschreibt. Für reine Messwert-Themen kann `retain: true` sinnvoll sein, damit ein Wert nach Neustart sofort verfügbar ist. Discovery nutzt `homeassistant/.../config` und wird bei Broker-Neuverbindung sowie bei Home-Assistant-Start erneut veröffentlicht.

Beispielaktion für eine Nachricht (im YAML-Editor einer Home-Assistant-Aktion):

```yaml
action: mqtt.publish
data:
  topic: pironman_oled/message/set
  payload: "Waschmaschine fertig"
  qos: 1
  retain: false
```

Beispielaktion für ein eigenes Messwert-Thema (Entitäts-ID ersetzen):

```yaml
action: mqtt.publish
data:
  topic: haus/aussen/temperatur
  payload: "{{ states('sensor.aussentemperatur') }}"
  qos: 1
  retain: true
```

Mit direkter Entitätsauswahl ist für die Anzeige einer Home-Assistant-Entität keine solche Automation nötig.

## Technik und Zugriff

- SSD1306, 128 × 64, `/dev/i2c-1`, Adresse `0x3C`.
- Oberfläche über Home Assistant Ingress auf internem Port 8099; kein zusätzlicher Host-Port.
- Home-Assistant-API für Entitätsliste und Zustände; die Anwendung führt ausschließlich GET-Abfragen aus. Die technische Supervisor-Berechtigung `homeassistant_api` ist umfassender und entspricht API-Zugriff als Administrator. Token bleibt im Container und wird nicht an die Weboberfläche gegeben.
- MQTT für Discovery, Steuerbefehle und eigene Messwert-Themen. Broker-Anmeldung bleibt im Container.
- Zeitzone standardmäßig `Europe/Berlin`, inklusive Sommerzeit.
- Entitätsabfrage einstellbar von 2–60 Sekunden; Displayaktualisierung jede Sekunde.
- Schutzmodus bleibt aktiv; keine Docker-API, kein Vollzugriff auf Geräte.

## Fehlersuche

1. Statusanzeigen in der Oberfläche prüfen: OLED, MQTT, Home Assistant.
2. Add-on-Protokoll auf Initialisierung oder Gerätefehler prüfen.
3. Fehlen Steuerelemente, MQTT-Integration und Broker prüfen; anschließend Add-on neu starten.
4. Bei „HA offline“ API-Berechtigung und Home-Assistant-Verfügbarkeit prüfen.
5. Bei „Warte auf MQTT“ Thema exakt vergleichen; Groß-/Kleinschreibung beachten.
6. Bei „Wert nicht lesbar“ JSON-Pfad, Attribut oder Sensordaten prüfen.

Autostart ist standardmäßig aktiviert. Nach einem Update Einstellungen und Protokoll kontrollieren.


## Quellen

- [Home Assistant: App-Konfiguration](https://contributors.home-assistant.io/apps/reference/configuration/)
- [Home Assistant: MQTT Text](https://www.home-assistant.io/integrations/text.mqtt/)
- [Home Assistant: MQTT Discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery)


## Systemübersicht mit Balken

Unter „Layout“ zwischen vier freien Zeilen und der Systemübersicht wählen. Die Systemübersicht zeigt Uhrzeit, zwei Balken, zwei mittlere Werte, eine optionale Text-/Lüfterzeile und eine Fußzeile auf 128 × 64 Pixeln. Alle sechs Datenfelder lassen sich frei belegen, beispielsweise mit CPU, RAM, CPU-Temperatur, freiem Speicher, Lüfterstatus und IP-Adresse. Die Vorschau verwendet dasselbe Pixelbild wie der OLED-Treiber.

Für jede Kennzahl eine Home-Assistant-Entität und optional ein Attribut auswählen. Beliebige numerische Zustände, Textzustände und Attribute sind möglich. Beschriftung, Einheit, Nachkommastellen und Faktor sind pro Datenfeld einstellbar. Die beiden Balken bilden numerische Werte nach Anwendung des Faktors im Bereich 0–100 ab; außerhalb dieses Bereichs wird die Balkenlänge begrenzt. Einstellungen der Vier-Zeilen-Ansicht und der Systemübersicht werden getrennt gespeichert. Fehlende Werte erscheinen als `--`; Balken werden bei fehlenden Werten nicht gefüllt. Werte außerhalb 0–100 werden nur für die Balkenlänge begrenzt.

Ohne Entität nutzt CPU/RAM/CPU-Temperatur lokale Systemwerte. SSD-Temperatur und Lüfter werden automatisch nur bei genau einer passenden Entität ermittelt. Bei mehreren Treffern eine Quelle auswählen. Für die IP eine Entität wählen oder den eigenen IP-Text pflegen; der eigene Text wird nicht automatisch aktualisiert. Eine Nachricht ersetzt im Systemlayout die Text-/Lüfterzeile, sofern sie eingeblendet ist. Die freien Displayzeilen und ihre Formatierungen bleiben beim Layoutwechsel gespeichert.

## Datenfelder und freier Speicher

Alle sechs Datenfelder erlauben beliebige Entitäten und Attribute. Beschriftung, Einheit, Nachkommastellen (-1 = automatisch) und Umrechnungsfaktor sind pro Feld einstellbar. Eine leere Einheit übernimmt bei Entitätszuständen die Einheit aus Home Assistant. Die Balken bleiben auf 0–100 begrenzt. Die beiden mittleren Felder haben jeweils 63 Pixel Breite; kurze Beschriftungen verwenden.

Für freien Massenspeicher unter „Wert rechts“ die passende Entität wählen, Beschriftung „Frei“, Einheit leer lassen, Nachkommastellen 0 und Faktor 1 einstellen. Dadurch wird z. B. „Frei: 132GiB“ angezeigt. Textzustände und Attribute sind ebenfalls darstellbar; lange Werte werden am Displayrand gekürzt.

## Text-/Lüfterzeile ausblenden

Unter Systemübersicht → Datenquellen die Option „Text-/Lüfterzeile anzeigen“ ausschalten und speichern. Der übrige Inhalt verteilt sich über die volle Höhe; Schrift und Balken werden größer. Die Quellen und Formatierungen bleiben erhalten. Nachrichten in der ausgeblendeten Zeile sind ebenfalls unsichtbar. Erneutes Einschalten stellt das bisherige Layout wieder her. Die Lüftersteuerung selbst wird dadurch nicht verändert.

## IR-Empfänger und Tasten anlernen

Unter „Infrarot-Fernbedienung“ den IR-Empfang aktivieren. Der Empfänger IRM-56384 sitzt an GPIO13; Jumper J8 muss gesteckt sein. Die Erweiterung belegt ausschließlich GPIO13 als Eingang auf `/dev/gpiochip0` und prüft vorher Chiplabel `pinctrl-rp1` und Pinname `GPIO13`. Ein bereits belegter Pin wird nicht übernommen. Es sind kein Host-Neustart und keine Bootänderung notwendig. Display und IR-Konfiguration werden getrennt gespeichert.

1. IR-Fernbedienung auf den Gehäuseempfänger richten, Taste kurz drücken und loslassen.
2. Sobald ein Signal angezeigt wird, einen Namen eingeben und innerhalb von 30 Sekunden „Letztes Signal als Taste speichern“ wählen.
3. Home Assistant → Einstellungen → Automationen & Szenen → Automation erstellen → Auslöser → Gerät → Pironman 5 OLED → angelernte Taste auswählen. Die gewünschte Aktion im Home-Assistant-Editor festlegen.

Zusätzlich entsteht eine MQTT-Ereignisentität „IR-Tastendruck“. Das nicht gespeicherte MQTT-Ereignis unter `pironman_oled/ir/event` enthält `event_type: press`, `key` und `key_id`. Je Taste gibt es ein MQTT-Gerätetrigger-Thema `pironman_oled/ir/key/<key_id>` mit Nutzlast `press`. Unbekannte Signale und kurze Wiederholtelegramme lösen keine Automation aus. Bei MQTT-Ausfall werden Tastendrücke nicht zum späteren Ausführen gepuffert.

Der Empfänger vergleicht angelernte Puls-/Pausenfolgen mit Toleranz; es gibt keine garantierte Unterstützung jeder Fernbedienung. Er verarbeitet demodulierte IR-Signale, keine Bluetooth- oder Funkfernbedienungen. Manche IR-Protokolle verwenden wechselnde Toggle-Bits. Falls jeder zweite Druck nicht erkannt wird, beide Signalvarianten unter demselben Tastennamen speichern (bis zu sechs Varianten). Maximal 32 Tasten. Für einen erneuten Druck derselben Taste mindestens 350 ms Pause lassen. Lange Telegramme mit mehr als 300 Zeitabschnitten oder Pausen ab 15 ms innerhalb eines Telegramms benötigen gegebenenfalls eine angepasste Decodierung.

Die lokale Datei `/data/ir.json` enthält Aktivierung, Tastennamen und Signalvarianten und bleibt bei Updates erhalten. Die Live-Statusanzeige zeigt „Empfang bereit“, sobald der Eingang erfolgreich geöffnet ist; das ersetzt noch keinen Test mit einer echten Fernbedienung. Bei fehlendem Empfang zuerst Batterie, Ausrichtung und Jumper J8 prüfen. Ein Fehler in der IR-Anbindung wird getrennt angezeigt.

Quellen: [SunFounder IO-Board](https://docs.sunfounder.com/projects/pironman5/en/latest/pironman5/hardware/io_board.html), [libgpiod](https://libgpiod.readthedocs.io/en/master/python_line_settings.html), [MQTT Event](https://www.home-assistant.io/integrations/event.mqtt/).
