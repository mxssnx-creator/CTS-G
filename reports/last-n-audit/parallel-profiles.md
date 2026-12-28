# Parallele Stage-Profile auf Stable-22

In den Last-N-Einstellungen lassen sich unter **Additional parallel stage profiles** zwei feste Profile einzeln zuschalten. Neue Standardeinstellungen und das gespeicherte X01-Overlay aktivieren beide. Bestehende eigene Profile ohne `parallel` und das Minimal-Preset behalten ihre bisherige Auswahl. Mit `"parallel":[]` läuft nur das Hauptprofil.

| Profil | Base | Main | Real | Exec | Zusatzprüfung |
|---|---|---|---|---|---|
| primary | konfigurierbar | konfigurierbar | konfigurierbar | konfigurierbar | X01 mit 2 bp und 5+5 |
| activity | Long 10 | Short 4 | Short 4 | Short 5 | 0,5 bp Stress und zwei profitable Viererblöcke |
| stable03 | Long 12 | Short 4 | Short 4 | Short 5 | Kosten-Score ≥ 1,27 |

Short und Long bezeichnen hier Fensterlängen. Die Richtung der Position ist separat. Das Zusatzprofil übernimmt aus [Stable-03#](https://github.com/mxssnx-creator/CTS-G/tree/cddf11a892cf68e283541f90b35a9975d358b360) die Tier-1-Prüfung. Es verwendet die letzten 12 bis 15 vor der Entscheidung geschlossenen Positionen innerhalb von maximal 480 Minuten. Der historische Score ist `round(1 + 0.1 × Mittelwert(Nettoergebnis / Kosten), 4)`. Er unterscheidet sich vom Gewinnfaktor. Die damalige Ausweichregel für unbestätigte Sets bleibt aus. Real verlangt weiterhin PF über 1. Für Core zählen nach Exec End mindestens 20 ausgeführte Abschlüsse je Set.

Jedes Profil hat 2.880 Base-Sets und 3.788 Trailing-Sets. Die Primär-IDs bleiben bestehen. Die Zusatz-IDs enthalten vor 1m den Profilnamen. TP, Richtung, Stop, Typ, Profil und Lane bestimmen die Zuordnung der Ergebnisse. Identische unveränderliche Marktdaten können gemeinsam genutzt werden. Auto-SL trennt die Profile und TP-Stufen und vergleicht innerhalb einer Gruppe die Stop-Varianten. Eine Sperre des Stammsets gilt auch für seine Varianten. Eine einzelne Zusatzsperre betrifft nur diese Variante. Kontolimits, Risiko und die Auswahl je Symbol und Richtung bleiben gemeinsam.

## Abgleich mit dem Kontrolllauf

10 BingX-Symbole, Minutenkerzen, 27.12.2026 von 16 bis 17 Uhr UTC. Verkürzter Funktionstest mit 120 Minuten je Stage und 300 von 2.970 angeforderten Minuten Vorlauf. Die Tabelle zählt bestandene Prüfungen. Mehrere Folgefenster und wiederholte Prüfungen desselben Sets sind möglich.

| Profil | Base | Main | Real | Exec | Exec mit voller Stichprobe vor PF-Prüfung |
|---|---:|---:|---:|---:|---:|
| primary | 5.886 | 12.787 | 4.620 | 180 | 360 |
| activity | 3.168 | 759 | 224 | 20 | 20 |
| stable03 | 966 | 72 | 0 | 0 | 0 |

Alle 169 vorhandenen Stage-Zeilen des Hauptprofils stimmen bei Prüfumfang, vollständigen Stichproben, Freigaben und Gewinn-/Verlustsummen auf neun Nachkommastellen mit dem Einzellauf überein. Alle 60 Engine-Abgleiche für Freigabe und Rangfolge bestanden. Nur Base-Sets mit Brutto-TP 2 erreichten Exec. Keine simulierte Order wurde ausgeführt. Damit fehlen realisierter PF, Drawdown und ein belastbarer Vergleich positiver Stunden. Die 124 synthetischen Gewinnfolgen für beide Zusatzprofile, beide Richtungen und alle 31 Brutto-Ziele 2–32 testen die technische Erreichbarkeit von Exec. Ein eigenes Brutto-Ziel 1 fehlt im X01-Profil.

[Detaildaten je Profil und Ziel](parallel-profiles.csv) enthalten auch Nullzeilen. Bei Trailing bezeichnet die Stufe die Aktivierungsschwelle. Reproduktion mit denselben Overlay-Einstellungen und den beiden trade_sim-Berichten über `python scripts/summarize_parallel_profiles.py parallel.json primary.json detail.csv`.

Im früheren [Filtervergleich](filter-grid.csv) erzielte die Aktivitätsvariante im untersuchten Ausschnitt 259 Exec-Abschlüsse mit PF 0,747 und 24 positiven gegenüber 48 negativen Stunden. Nach Exec End blieben 68 mit PF 0,904 und keine Core-Freigabe. Die Aktivierung folgt der gewünschten Voreinstellung. Ein Vorteil im Handel ist offen.

Im separaten [Test für Stunden ohne vorherigen Abschluss](../quiet-hour-probe.json) bestand für Axis+Block und Relate jeweils keine von 432 Varianten die PF-Prüfung nach Kostenstress in allen drei Trainingsabschnitten. Diese Zusatzsignale bleiben deaktiviert.
