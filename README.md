# KNX Bridge für Home Assistant

Verbindet Home-Assistant-Entitäten mit KNX-Gruppenadressen – ohne Automationen:

- **Auf KNX hören** – ein KNX-Taster steuert ein oder mehrere Geräte in Home Assistant (z. B. ein Hue-Licht
  oder alle Lichter im Erdgeschoss). Optional wird der Zustand zurückgemeldet, z. B. für die LED im Taster.

> **Hinweis zur Entwicklung mit KI:** Diese Integration entwickle ich mit Unterstützung von
> [Claude](https://www.anthropic.com/claude), einem KI-Assistenten von Anthropic. Code und Dokumentation
> entstehen zu großen Teilen im Dialog mit Claude. Ich entscheide über jede Änderung und bin als Maintainer
> dafür verantwortlich. Fehler oder Auffälligkeiten bitte als [Issue](https://github.com/JoBenk17B/knx-bridge/issues) melden.
>
> *This integration is developed with the help of Claude, an AI assistant by Anthropic. I review every change and remain responsible as maintainer.*

## Voraussetzungen

- Home Assistant **2026.3** oder neuer.
- Die offizielle KNX-Integration ist eingerichtet und verbunden.

## Installation über HACS

1. HACS → ⋮ (oben rechts) → **Benutzerdefinierte Repositories**
2. URL `https://github.com/JoBenk17B/knx-bridge` eintragen, Typ **Integration**, hinzufügen.
3. „KNX Bridge“ in HACS suchen → **Herunterladen** → Home Assistant neu starten.

## Manuelle Installation

1. Den Ordner `custom_components/knx_bridge` nach `/config/custom_components/knx_bridge` kopieren
   (z. B. mit dem Samba-Share, dem File editor oder per SSH).
2. Home Assistant neu starten.

## Einrichten

1. **Einstellungen → Geräte & Dienste → Integration hinzufügen → „KNX Bridge“**.
2. Bei der KNX Bridge auf **„Zuordnung hinzufügen“** klicken, Geräte wählen und Gruppenadressen eintragen.

Gruppenadressen werden dreistufig eingegeben: Hauptgruppe/Mittelgruppe/Untergruppe, z. B. `1/2/3`.
Das Icon im Ordner `brand/` zeigt Home Assistant ab Version 2026.3 automatisch an (ggf. Browser-Cache leeren).
In der HACS-Übersicht selbst fehlt das Icon vorerst noch: HACS lädt Icons bisher nur aus dem
`home-assistant/brands`-Repository und kennt den lokalen `brand/`-Ordner noch nicht.

## Auf KNX hören

| Gerät | Eingänge (vom Bus) | Rückmeldung (an den Bus, optional) |
|---|---|---|
| Licht | Schalten (1.001), Helligkeit (5.001), relativ dimmen (3.007) | Schalten (1.001), Helligkeit (5.001) |
| Schalter, input_boolean, Lüfter, Sirene, Luftbefeuchter, Automation | Schalten (1.001) | Schalten (1.001) |
| Rollladen/Jalousie | Auf/Ab (1.008), Stopp/Lamellenschritt (1.007), Position (5.001), Lamelle (5.001) | Position (5.001), Lamelle (5.001) |
| Schloss | Verriegeln/Entriegeln (1.001) | Verriegelt (1.001) |
| Klima | Solltemperatur (9.001) | Solltemperatur (9.001), Ist-Temperatur (9.001) |
| Szene, Skript, Taste | Auslösen (1.001) oder KNX-Szene (17.001/18.001) | – |

Eingänge dürfen mehrere Gruppenadressen haben (mit Komma trennen), z. B. zwei Taster für dieselbe Lampe.
Dieselbe Gruppenadresse darf in mehreren Zuordnungen vorkommen.

Rückmeldungen werden bei jeder Zustandsänderung gesendet und einmal nach dem Start von Home Assistant.
Fragt ein KNX-Gerät eine Rückmelde-Adresse ab (Lesen), antwortet die Bridge mit dem aktuellen Zustand.

## Mehrere Geräte in einer Zuordnung (Zentralfunktion)

Eine Zuordnung kann mehrere Geräte gleichzeitig steuern, z. B. „Erdgeschoss aus“ oder „Alle Türen zu“.
Einfach im ersten Schritt mehrere Geräte wählen und optional einen **Name** vergeben.
Die Art wird automatisch erkannt: nur Lichter → Licht (mit Helligkeit/Dimmen), Lichter gemischt mit
Schaltern/Lüftern → Ein/Aus, sonst nur gleiche Arten (nur Schlösser, nur Rollläden, nur Thermostate,
Szenen/Skripte/Tasten). Andere Mischungen (z. B. Licht + Rollladen) gehen nicht in eine Zuordnung.
Dafür einfach zwei Zuordnungen mit derselben Gruppenadresse anlegen.

**Rückmeldung:** Bei mehreren Geräten wählst du auf der zweiten Seite unter **„Rückmeldung von“**,
welches Gerät seinen Zustand an KNX zurückmeldet. Alternativ wählst du einen **Helfer**, z. B.
eine Gruppe (Einstellungen → Geräte & Dienste → Helfer → Gruppe) oder einen Template-Helfer.
In der Liste stehen nur Helfer (Gruppen, Template-, Ein/Aus-Helfer …), keine normalen Geräte.
Gibt es noch keinen passenden, führt der Link **„Helfer erstellen“** im Formular zur Helfer-Verwaltung.
So bestimmst du selbst, wann die Taster-LED leuchtet. Beispiele:

- Lichter-Gruppe: an, solange mindestens ein Licht an ist.
- Schloss-Gruppe: entriegelt, solange mindestens ein Schloss offen ist.
- Template-Binärsensor bei Schlössern: an = offen, aus = verriegelt.

Im Modus **„Umschalten“** entscheidet die Rückmeldung: meldet sie „an“, wird alles ausgeschaltet,
sonst alles eingeschaltet. So laufen die Geräte nie auseinander.

## KNX-Szenen

Taster und Visualisierungen senden Szenen oft als Szenennummer (DPT 17.001 bzw. 18.001) auf **eine** Gruppenadresse.
Lege dafür je HA-Szene oder -Skript eine Zuordnung an, trage überall dieselbe Eingangs-Adresse ein und
setze die **KNX-Szenennummer** (1–64, wie in der ETS). Beispiel: Adresse `5/0/1`, Szene 1 → `scene.abend`,
Szene 2 → `script.kino`.

Speicher-Telegramme (langer Tastendruck, „Szene lernen“) werden ignoriert, weil Home Assistant
eine Szene nicht dauerhaft per Dienst überschreiben kann.

## Tipps für die ETS

- **Einfachster Fall:** Taster-Kanal auf „Um“ oder „Ein“, eigene Gruppenadresse anlegen, in der Bridge Modus **„Umschalten“** wählen.
  Darauf achten, dass der Taster pro Druck nur **ein** Telegramm sendet (nicht zusätzlich beim Loslassen).
- **Mit Status-LED:** Eine zweite Gruppenadresse als Rückmeldung anlegen und mit dem Status-/LED-Objekt des Tasters verbinden.
  Verbindest du sie zusätzlich mit dem Schaltobjekt, kennt der Taster immer den aktuellen Zustand. Dann passt auch der Modus **„Wert übernehmen“**.
- **Dimmen:** Taster-Kanal auf „Dimmen“ stellen. Kurz drücken sendet auf die Schalt-Adresse, lang drücken auf die Dimm-Adresse (3.007).
- **Rollladen:** HA zählt 100 = offen, KNX üblicherweise 0 % = offen. Die Option „KNX-Konvention“ rechnet das um (Standard: an).
- **Jalousie mit Lamellen:** Lang drücken auf die Auf/Ab-Adresse, kurz drücken auf die Stopp/Schritt-Adresse.
  Kurz drücken stoppt eine laufende Fahrt, im Stand verstellt es die Lamelle um je 10 %.

## Sicherheit

Ein Schloss lässt sich über KNX auch **entriegeln**. Wer Telegramme auf die Bus-Adresse senden kann, kann damit die Tür öffnen.
Für Haustüren nur verwenden, wenn dein Bus entsprechend abgesichert ist.

## Fehlersuche

In `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.knx_bridge: debug
```

Die Bridge abonniert Telegramme über den offiziellen `knx.telegram`-Trigger.
Ist der nicht verfügbar, nutzt sie automatisch `knx_event` (Warnung im Log). In diesem Fall die KNX Bridge neu laden, wenn die KNX-Integration selbst neu geladen wurde.

## Lizenz

MIT – siehe [LICENSE](LICENSE).
