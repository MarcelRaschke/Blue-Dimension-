# Lokales Sprachmodell mit llama.cpp in Termux

Diese Anleitung beschreibt, wie auf einem Android-Gerät mit wenig Arbeitsspeicher ein kleines Sprachmodell mit llama.cpp in Termux läuft. Sie ergänzt die Anleitung zu Pi in `docs/TERMUX.md` und setzt eine funktionierende Termux-Installation voraus.

## Referenzgerät und Speicherbudget

Die Schritte sind auf ein Gerät mit ARM64 (`aarch64`) und rund 3 GB Arbeitsspeicher ausgelegt. Gemessen wurde mit `free -h`:

```
               total        used        free      shared  buff/cache   available
Mem:           2.9Gi       1.8Gi       246Mi       6.7Mi       1.2Gi       1.1Gi
Swap:          1.4Gi       543Mi       925Mi
```

Maßgeblich ist die Spalte `available`, hier etwa 1,1 GiB. Darin müssen Modellgewichte und Kontext-Cache zusammen Platz finden. Der Swap ist auf Android keine Lösung: Weicht ein Modell dorthin aus, wird die Ausgabe extrem langsam. Termux kann keinen zram-Swap einrichten.

Mixture-of-Experts-Modelle helfen auf dieser Hardware nicht. Pro Token sind zwar nur wenige Parameter aktiv, das gesamte Modell muss aber im Speicher liegen. Ein Modell wie Mixtral 8x7B braucht in Q4 rund 26 GB und scheidet aus.

## Voraussetzungen

- Termux aus GitHub oder F-Droid, nicht aus dem Google Play Store.
- Mindestens ca. 1 GiB in der Spalte `available`, besser mehr.
- Freier Speicherplatz für das Modell, rund 0,4 bis 0,8 GB.

Keinen X-Server und keine grafische Oberfläche betreiben. Ein laufender X-Server mit Termux:X11 kostet rund 200 MiB, die dem Modell fehlen. Für llama.cpp reicht das Terminal.

## Schritt 1: Speicher freigeben

Falls ein X-Server läuft, beenden:

```
pkill -f com.termux.x11
```

Die App Termux:X11 schließen und andere Apps im Hintergrund beenden. Danach den Speicher prüfen:

```
free -h
```

Ziel ist ein Wert von 1,1 GiB oder mehr in der Spalte `available`.

## Schritt 2: Werkzeuge installieren

```
pkg install git cmake clang make
```

## Schritt 3: llama.cpp bauen

Quellcode holen:

```
git clone https://github.com/ggml-org/llama.cpp
cd llama.cpp
```

Konfigurieren und mit wenigen Threads bauen, damit der Compiler den Speicher nicht sprengt:

```
cmake -B build -DLLAMA_CURL=OFF
cmake --build build --config Release -j2
```

Bricht der Build wegen Speichermangels ab, mit `-j1` wiederholen. Der Build dauert auf einem Mobilgerät mehrere Minuten.

## Schritt 4: Modell laden

Ein kleines Modell im GGUF-Format laden, quantisiert auf Q4. Passend sind Modelle der 0,5- bis 1-Mrd.-Klasse, zum Beispiel eine Quantisierung von Qwen2.5-0.5B-Instruct oder Llama-3.2-1B-Instruct von Hugging Face. Die Dateien liegen bei etwa 0,4 bis 0,8 GB. Die genauen Dateinamen und Lizenzen vor dem Download auf der jeweiligen Modellseite prüfen.

Die Modelldatei im internen Speicher von Termux ablegen, zum Beispiel in `~/models`. Ein externer Speicher über USB-OTG ist unter Termux nur eingeschränkt zugänglich und bringt hier keinen Vorteil.

## Schritt 5: Modell starten

Mit kleinem Kontext starten:

```
./build/bin/llama-cli -m ~/models/modell.gguf -c 1024 -t 4 -n 128 -p "Test"
```

Bedeutung der Optionen:

- `-c 1024` begrenzt den Kontext auf 1024 Token und hält den Cache klein.
- `-t 4` verwendet vier Rechenthreads.
- `-n 128` begrenzt die Länge der Antwort.

## Schritt 6: Speicher während der Inferenz beobachten

In einem zweiten Termux-Fenster:

```
free -h
```

Bleibt `available` unter 300 MiB, den Kontext mit `-c` verkleinern. Beendet Android den Prozess, ist der Speicher zu knapp: kleineres Modell oder kleinerer Kontext wählen. Termux sollte dabei im Vordergrund bleiben, sonst beendet Android Hintergrundprozesse bei Speicherdruck.

## Grenzen

Ein Sprachmodell hört keine Audiodateien. Für Key und BPM von Tracks eignen sich Audio-Werkzeuge wie aubio oder librosa. Das Modell taugt eher dazu, Ergebnisse zu sortieren oder Tags zu formulieren. Ob die genannten Pakete unter Termux verfügbar sind, mit `pkg search` prüfen.

## Fehlerbehebung

**Der Build bricht ab.** Meist fehlt Speicher. Mit `-j1` wiederholen und andere Apps schließen. Schlägt die Konfiguration wegen libcurl fehl, ist `-DLLAMA_CURL=OFF` bereits gesetzt. Andernfalls die Fehlermeldung von CMake prüfen.

**Das Modell wird von Android beendet.** `available` ist zu niedrig. Kontext verkleinern, Hintergrund-Apps schließen oder ein kleineres Modell wählen.

**Antworten kommen sehr langsam.** Das Modell liegt vermutlich zum Teil im Swap. Ein kleineres Modell oder eine stärkere Quantisierung wählen.

**Termux:X11 meldet „Waiting For Debugger“.** Das ist eine Android-Entwickleroption, kein Fehler von Termux:X11. Unter Entwickleroptionen die Debug-App zurücksetzen und „Auf Debugger warten“ ausschalten. Für llama.cpp wird Termux:X11 nicht benötigt.
