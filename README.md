# Energielage Deutschland für Home Assistant

Zeigt die Stromlage in Deutschland: aktueller Strommix, Import und Export mit Zusammensetzung, Statistik seit 2024 und einen Kalender der Dunkelflauten.

Datenquelle: [energy-charts.info](https://www.energy-charts.info) (Fraunhofer ISE), Lizenz [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.de). Antwortet diese Quelle nicht, springt [SMARD.de](https://www.smard.de) der Bundesnetzagentur ein, Lizenz ebenfalls CC BY 4.0. Die Auswertung ist eine eigene Berechnung. Das Projekt steht in keiner Verbindung zum Fraunhofer ISE oder zur Bundesnetzagentur.

## Installation

1. In HACS dieses Repository als benutzerdefiniertes Repository vom Typ „Integration“ hinzufügen und herunterladen.
2. Home Assistant neu starten.
3. Unter Einstellungen > Geräte & Dienste die Integration „Energielage Deutschland“ hinzufügen. Zugangsdaten sind nicht nötig.
4. Ein leeres Dashboard mit der URL `energielage-deutschland` anlegen und den Inhalt von [`dashboard.json`](dashboard.json) im Rohkonfigurationseditor einfügen.

Die Karte wird von der Integration selbst geladen. Eine Dashboard-Ressource ist nicht nötig.

Der erste Abruf der Historie dauert mehrere Stunden, weil die Schnittstelle nur zwei Anfragen pro Minute erlaubt. Deutschland kommt zuerst, danach die Nachbarländer. Aktuelle Werte sind sofort da.

## Rechenweg

- **Energie:** Viertelstundenleistung mal 0,25 Stunden, Tage nach deutscher Ortszeit. Fehlende Werte bleiben Lücken und zählen nicht als null.
- **Import und Export:** physikalische Grenzflüsse, je Viertelstunde und Land getrennt summiert.
- **Zusammensetzung des Imports:** Menge je Land mal Strommix dieses Landes zur selben Zeit. Das ist eine Näherung ohne Transit. Fehlt der Mix, steht dort „Unbekannt“.
- **Dunkelflaute:** Leistung von Wind und Solar geteilt durch die installierte Leistung, als gleitendes 48-Stunden-Mittel unter 6 %, nach Mockert et al. 2023, [DOI 10.1002/met.2141](https://doi.org/10.1002/met.2141). Eine amtlich einheitliche Definition gibt es nicht.
- **Angespannt:** 6 bis 10 %, eine eigene Vorstufe. Beide Schwellen lassen sich in Home Assistant ändern.
- **Kalendertag:** Ein Tag bekommt eine Stufe, wenn mindestens 6 seiner Stunden dazugehören.

## Ersatzquelle SMARD

Nach zwei Fehlversuchen bei Energy-Charts holt die Integration Erzeugung, Last, physikalische Grenzflüsse, installierte Leistung und Day-Ahead-Prognose von SMARD, auch die Historie. Ein Tag stammt immer ganz aus einer Quelle. Sobald Energy-Charts wieder antwortet, ersetzen dessen Werte die von SMARD.

- Fehlen bei SMARD in den letzten Tagen Messwerte für Wind und Solar, steht vorläufig die Day-Ahead-Prognose, sichtbar gekennzeichnet. Messwerte ersetzen sie später.
- Den Strommix der Nachbarn hat SMARD nur für Österreich und Luxemburg. Der übrige Importmix steht als „Unbekannt“.
- Die installierte Leistung nennt SMARD zum 1. Januar. Zwischen zwei Jahren wird linear gerechnet, im laufenden Jahr fehlt der Zubau. Die Auslastung fällt dann etwas zu hoch aus.

Die Ansicht „Methodik“ vergleicht das 3. Quartal 2026 mit den Zahlen des Statistischen Bundesamts und zeigt die Abweichungen.

Die Ansicht „Quellen“ listet je Kachel, woher die Werte stammen und was selbst gerechnet ist.

## Tests

`pytest tests` prüft Zeitumstellung, Energie, Import und Export, Lücken, das 48-Stunden-Fenster, das Verhalten bei zu vielen Anfragen und die Umrechnung der SMARD-Daten.
