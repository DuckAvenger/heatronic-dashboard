# Heatronic Dashboard

Et lille webdashboard til en **Junkers/Bosch Heatronic**-varmekedel med **FW120**-regulator, bygget oven på [hometop_HT3](https://github.com/norberts1/hometop_HT3) og kørende på en Raspberry Pi. Det viser temperaturer, drift og FW120's status på telefon og computer og kan sætte anlægget i **ferietilstand** (frostsikring) med det samme eller på et planlagt tidspunkt.

[![Licens: GPL-3.0](https://img.shields.io/badge/licens-GPL--3.0-blue.svg)](LICENSE)
[![Bygger på hometop_HT3](https://img.shields.io/badge/bygger%20p%C3%A5-hometop__HT3-orange.svg)](https://github.com/norberts1/hometop_HT3)

> **Bygger på [hometop_HT3](https://github.com/norberts1/hometop_HT3).** Dashboardet kan ikke bruges uden det projekt: HT3 læser busdata fra varmeanlægget og gemmer dem i RRD-filer, som dashboardet viser, og HT3's `ht_netclient.py` sender kommandoerne til ferietilstand. Se [Bygger på hometop_HT3](#bygger-på-hometop_ht3).

- [Indledning](#indledning)
- [Bygger på hometop_HT3](#bygger-på-hometop_ht3)
- [Funktioner](#funktioner)
- [Forudsætninger](#forudsætninger)
- [Screendumps](#screendumps)
- [Installation](#installation)
- [Konfiguration](#konfiguration)
- [Sådan virker det](#sådan-virker-det)
- [Sikkerhed](#sikkerhed)
- [Fejlfinding](#fejlfinding)
- [Kendte begrænsninger](#kendte-begrænsninger)
- [Krediteringer og licens](#krediteringer-og-licens)

---

## Indledning

HT3-projektet læser busdata fra varmeanlægget via et ht_piduino/ht_pitiny-kort og gemmer dem i RRD-filer. Til visning har HT3 grafiske værktøjer (HT3_Analyser og HT3_Systemstatus), som kræver en skærm. Dette dashboard er en tynd webside oven på de samme RRD-filer, så du kan se anlægget fra en browser, uden at HT3 selv skal ændres.

Dashboardet er **én Python-fil uden afhængigheder** (kun Python 3 og `rrdtool`, som HT3 allerede bruger). Det er skrevet til at køre på en gammel Raspberry Pi 1 Model B.

**Det viser kun det, Heatronic-bussen faktisk indeholder.** Der er hverken gasforbrug eller elforbrug på bussen, så de vises ikke og estimeres ikke.

## Bygger på hometop_HT3

**[hometop_HT3](https://github.com/norberts1/hometop_HT3)** ("Pimp your heater") af [norberts1](https://github.com/norberts1) er et Python-projekt til at registrere, styre og vise data fra Junkers/Bosch-varmeanlæg med Heatronic/EMS2-bus. Det er licenseret under **GPL-3.0**.

Sådan bruger dashboardet HT3:

| HT3-del | Bruges til |
|---|---|
| `ht_proxy.py` | Læser den serielle port og leverer rå busdata |
| `ht_collgate.py` | Dekoder busdata og gemmer dem i RRD-filer, som dashboardet læser |
| `ht_netclient.py` | Sender `-b frost` og `-b auto` til anlægget (ferietilstand) |
| ht_piduino / ht_pitiny | Kort, der kan både modtage og sende på bussen. HT3's README beskriver dem og de øvrige kort |

Dashboardet har **samme licens som HT3 (GPL-3.0)**. Det **indeholder ikke HT3's kode** og ændrer den ikke. Det læser kun de filer, HT3 skriver, og kalder `rrdtool` og `ht_netclient.py` som selvstændige programmer. Al hjælp til hardware, installation og selve kommunikationen med anlægget finder du i HT3's egen dokumentation og forum.

Dette projekt er privat og er ikke tilknyttet HT3's forfatter, Bosch eller Junkers. Fejl i dashboardet skal ikke meldes til HT3.

## Funktioner

**Fanen Oversigt**
- Temperaturer: udetemperatur, rumtemperatur, fremløbstemperatur og varmt vand. Den målte værdi står stort, og den indstillede værdi står som en farvet pille i samme boks. Retur, ΔT og blandeventil vises, hvis anlægget sender dem.
- FW120-status: driftsstatus (Auto/Manuel), temperaturniveau (Dag/Nat/Frostsikring) og cirkulationspumpe.
- Ferietilstand: **Start nu** eller **Planlæg start**, valgfrit sluttidspunkt og **Afslut**. Når ferietilstanden er aktiv, kontrollerer dashboardet, at FW120 faktisk viser frostsikring.

**Fanen Graf og drift**
- Temperaturforløb for 6 timer, 24 timer eller 7 dage. Hver temperatur har sin egen farve, de indstillede værdier er stiplede, og en markør viser alle værdier på et valgt tidspunkt, når du holder musen eller fingeren over grafen.
- Brænder, pumper, modulation, tryk, tællere fra fyret og koder.
- Modulation og brænderaktivitet som graf.

Siden opdaterer sig selv hver 5. sekund og virker på mobil og i mørkt tema. Valgt fane og PIN huskes, så længe browserfanen er åben.

## Forudsætninger

### Hardware

| Komponent | Bemærkning |
|---|---|
| Junkers/Bosch **Heatronic 3** (HT3-bus/EMS) | Det anlæg, HT3 understøtter |
| **FW120** (eller en anden bus-regulator) | Dashboardet er brugt og afprøvet med FW120 |
| **ht_piduino** eller ht_pitiny | Kort, der kan både modtage og sende busdata. Ren modtagelse (HT3_Mini/Micro_Adapter) rækker til visning, men **ikke** til ferietilstand |
| Raspberry Pi | Kører hos mig på en Raspberry Pi 1 Model B |

### Software på Pi'en

| Krav | Bemærkning |
|---|---|
| **Python 3.7 eller nyere** | Bruger `ThreadingHTTPServer`, som kom i 3.7 |
| **rrdtool** (kommandolinjeprogrammet) | `sudo apt-get install rrdtool` |
| **[hometop_HT3](https://github.com/norberts1/hometop_HT3)** installeret og kørende | `ht_proxy.py` og `ht_collgate.py` skal køre, og HT3 skal gemme i **RRD** (HT3's standard). Dashboardet bruger *ikke* SQLite-databasen |
| Seriel port frigjort | Login-konsollen på den serielle port skal være slået fra, ellers kolliderer den med ht_piduino |

Ingen pip-pakker, ingen Node.js og ingen internetadgang under kørsel.

### Filer, dashboardet læser

Som standard i `~/hometop_HT3/HT3/sw/var/databases/`:

- `HT3_db_rrd_heizgeraet.rrd` (fyret)
- `HT3_db_rrd_warmwasser.rrd` (varmt vand)
- `HT3_db_rrd_heizkreis1.rrd` til `…heizkreis4.rrd` (FW120's varmekredse)

Ligger HT3 et andet sted, sættes `rrd_dir` i konfigurationen.

## Screendumps

Billederne er taget af dashboardet med **eksempeldata** og viser opbygningen. Din egen side ligger på `http://<navn-på-din-pi>:8081/` (hos mig `http://bosch:8081/`).

### Oversigt

![Oversigt med temperaturer, FW120-status og ferietilstand](docs/screenshots/oversigt.png)

### Ferietilstand

Aktiv, med kontrol af, at FW120 viser frostsikring:

![Ferietilstand er aktiv](docs/screenshots/ferietilstand-aktiv.png)

Planlagt til senere:

![Ferietilstand er planlagt](docs/screenshots/ferietilstand-planlagt.png)

### Graf og drift

![Temperaturforløb, drift og status](docs/screenshots/graf-og-drift.png)

Markøren viser værdierne for alle linjer på det tidspunkt, du peger på:

![Temperaturforløb med markør](docs/screenshots/graf-markoer.png)

### Mobil (lyst og mørkt tema)

<table>
  <tr>
    <td><img src="docs/screenshots/mobil-lys.png" alt="Mobilvisning, lyst tema" width="300"></td>
    <td><img src="docs/screenshots/mobil-moerk.png" alt="Mobilvisning, mørkt tema" width="300"></td>
  </tr>
</table>

## Installation

Der er syv trin. Trin 1 kan springes over, hvis HT3 allerede kører.

### 1. Installér og start hometop_HT3

Følg installationsvejledningen i [HT3-projektets repository](https://github.com/norberts1/hometop_HT3), da den afhænger af dit kort og din Pi. I korte træk:

```bash
sudo apt-get update
sudo apt-get install -y git python3 python3-serial python3-setuptools rrdtool
sudo adduser "$USER" dialout
git clone https://github.com/norberts1/hometop_HT3.git ~/hometop_HT3
```

Frigør den serielle port (log ud og ind igen efter `adduser`):

```bash
sudo raspi-config
```

Vælg *Interface Options → Serial Port*, svar **Nej** til login shell over seriel og **Ja** til seriel hardware, og genstart. Følg derefter HT3's trin for opsætning og for at oprette databaserne.

Kontrollér, at HT3 skriver friske data. Det andet tal må højst ligge et par minutter efter det første:

```bash
rrdtool lastupdate ~/hometop_HT3/HT3/sw/var/databases/HT3_db_rrd_heizgeraet.rrd | tail -1 | cut -d: -f1
date +%s
```

<details>
<summary>Start ht_proxy og ht_collgate automatisk (systemd)</summary>

Spring over, hvis HT3 allerede starter ved opstart. Rækkefølgen er proxy først og derefter collgate. Stien `~/hometop_HT3/HT3/sw` skal passe til din installation.

```bash
sudo tee /etc/systemd/system/ht_proxy.service >/dev/null <<EOF
[Unit]
Description=HT3 proxy (seriel port -> busdata)
After=network.target

[Service]
User=$USER
WorkingDirectory=$HOME/hometop_HT3/HT3/sw
ExecStart=/usr/bin/python3 ht_proxy.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo tee /etc/systemd/system/ht_collgate.service >/dev/null <<EOF
[Unit]
Description=HT3 collgate (dekoder busdata -> database)
After=ht_proxy.service
Requires=ht_proxy.service

[Service]
User=$USER
WorkingDirectory=$HOME/hometop_HT3/HT3/sw
ExecStartPre=/bin/sleep 3
ExecStart=/usr/bin/python3 ht_collgate.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now ht_proxy ht_collgate
```

</details>

### 2. Hent dashboardet

```bash
git clone https://github.com/DuckAvenger/heatronic-dashboard.git ~/heatronic-dashboard
cd ~/heatronic-dashboard
python3 --version    # skal være 3.7 eller nyere
```

### 3. Test, at dashboardet kan læse data

```bash
python3 ht_dashboard.py discover
```

Kommandoen skriver de rå felter fra RRD-filerne og viser, om ferietilstand er slået til. Se efter, at *Seneste opdatering* er få sekunder gammel:

```text
Kilde: /home/pi/hometop_HT3/HT3/sw/var/databases/HT3_db_rrd_heizgeraet.rrd
Seneste opdatering: 2026-12-21 08:20:08 (3 sek siden)

heizgeraet:
  T_vorlauf_soll       43.0
  T_vorlauf_ist        43.4
  ...
```

Får du en fejl fra `rrdtool`, så se [Fejlfinding](#fejlfinding).

### 4. Opret konfiguration (valgfrit, men nødvendigt til ferietilstand)

```bash
cp ht_dashboard.example.json ht_dashboard.json
nano ht_dashboard.json
chmod 600 ht_dashboard.json
```

Sæt en PIN, hvis du vil bruge ferietilstand:

```json
{
  "port": 8081,
  "control_pin": "vælg-en-pin"
}
```

Uden PIN er ferietilstand slået fra, og dashboardet er skrivebeskyttet. Filen ligger i `.gitignore`, så din PIN ikke ender på GitHub. Alle indstillinger står under [Konfiguration](#konfiguration).

### 5. Start manuelt og kig på siden

```bash
python3 ht_dashboard.py run
```

Åbn `http://<navn-eller-ip-på-din-pi>:8081/` i en browser. Du kan finde IP-adressen med `hostname -I`. Stop med `Ctrl+C`.

Historikken i graferne starter, første gang dashboardet kører. Der gemmes ét punkt i minuttet, så graferne er tomme i starten.

### 6. Start automatisk ved opstart (systemd)

```bash
sudo tee /etc/systemd/system/ht_dashboard.service >/dev/null <<EOF
[Unit]
Description=Heatronic dashboard
After=network.target

[Service]
User=$USER
WorkingDirectory=$HOME/heatronic-dashboard
ExecStart=/usr/bin/python3 $HOME/heatronic-dashboard/ht_dashboard.py run
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now ht_dashboard
systemctl status ht_dashboard --no-pager
journalctl -u ht_dashboard -n 20 --no-pager
```

Status skal vise `active (running)`. Planlagt start og automatisk slut på ferietilstanden virker kun, mens tjenesten kører.

### 7. Afprøv ferietilstand, før du stoler på den

Ferietilstand sender rigtige kommandoer til anlægget, så prøv den først i terminalen. Programmet `ht_netclient.py` stiller et spørgsmål om regulatortype, som besvares med `n` for en FW120/FR100-regulator:

```bash
cd ~/hometop_HT3/HT3/sw
echo n | python3 ht_netclient.py -b frost
```

Vent et par minutter, og se på dashboardet: **Temperaturniveau** skal skifte til *Frostsikring*, og rumtemperaturens indstillede værdi skal falde til frostsikringsværdien. Send derefter anlægget tilbage:

```bash
echo n | python3 ht_netclient.py -b auto
```

**Driftsstatus** skal gå tilbage til *Auto*. Virker begge, kan du bruge knapperne i dashboardet.

### Opdatering og afinstallation

```bash
cd ~/heatronic-dashboard && git pull && sudo systemctl restart ht_dashboard
```

Afinstallér med:

```bash
sudo systemctl disable --now ht_dashboard
sudo rm /etc/systemd/system/ht_dashboard.service
sudo systemctl daemon-reload
rm -rf ~/heatronic-dashboard
```

## Konfiguration

Alle indstillinger har en standardværdi. Du behøver kun at skrive dem, du vil ændre, i `ht_dashboard.json` ved siden af `ht_dashboard.py`.

| Indstilling | Standard | Betydning |
|---|---|---|
| `port` | `8081` | Port for websiden |
| `host` | `0.0.0.0` | Lyt-adresse. `127.0.0.1` låser siden til Pi'en selv |
| `rrd_dir` | `~/hometop_HT3/HT3/sw/var/databases` | Mappen med HT3's RRD-filer |
| `rrd_heater` | `HT3_db_rrd_heizgeraet.rrd` | Filnavn for fyret |
| `rrd_dhw` | `HT3_db_rrd_warmwasser.rrd` | Filnavn for varmt vand |
| `rrd_hc_pattern` | `HT3_db_rrd_heizkreis{n}.rrd` | Filnavn for FW120's kredse |
| `hc_circuits` | `4` | Antal varmekredse, der slås op |
| `db` | `ht_dashboard.sqlite` | Dashboardets egen historik |
| `keep_days` | `60` | Hvor længe historik gemmes |
| `stale_s` | `300` | Efter så mange sekunder vises "Data er ikke friske" |
| `scheduler_s` | `30` | Hvor ofte en planlagt ferietilstand tjekkes |
| `control_pin` | *(tom)* | PIN til ferietilstand. **Tom = ferietilstand er slået fra** |
| `netclient` | `~/hometop_HT3/HT3/sw/ht_netclient.py` | Sti til HT3's kommandoprogram |
| `netclient_stdin` | `"n\n"` | Svar på regulator-spørgsmålet |
| `netclient_timeout_s` | `30` | Tidsgrænse for en kommando |
| `holiday_temp` | `15` | **Kun visning** af frostsikringens temperatur. Selve temperaturen er indstillet på FW120 |
| `actions` | `-b frost` / `-b auto` | Kommandoerne bag *Start* og *Afslut* |

## Sådan virker det

### Datakilder

| I dashboardet | Fil | Felt |
|---|---|---|
| Udetemperatur | `heizgeraet` | `T_aussen` |
| Fremløbstemperatur, indstillet (fyr) | `heizgeraet` | `T_vorlauf_ist`, `T_vorlauf_soll` |
| Fremløb, indstillet (FW120) | `heizkreis1` | feltet med `flow_desired` i navnet |
| Retur, ΔT | `heizgeraet` | `T_ruecklauf` |
| Rumtemperatur | `heizkreis1` | `T_ist_HK` (målt), `T_soll_HK` (indstillet) |
| Varmt vand | `warmwasser` | felter med `ist` og `soll` i navnet |
| Driftsstatus | `heizkreis1` | `V_operation_status` |
| Temperaturniveau | `heizkreis1` | `V_tempera_niveau` |
| Cirkulationspumpe | `heizkreis1` | `V_hk_pumpe` |
| Flamme, motor, pumper | `heizgeraet` | `V_brenner_flamme`, `V_brenner_motor`, `V_heizungs_pumpe`, `V_speicher_pumpe`, `V_zirkula_pumpe` |
| Modulation, tryk, tællere | `heizgeraet` | `V_leistung`, `V_pressure`, `C_*` |

Felter uden værdi (`U` i RRD) skjules. Retur, blandeventil og lignende temperaturer skjules også, når værdien er 0. Udetemperaturen vises derimod ved 0,0 °C, fordi det er en gyldig udetemperatur.

### Hvad koderne betyder

FW120's koder er **afprøvet med regulatorens drejeknap på min egen FW120**. De stammer ikke fra en officiel beskrivelse og kan afvige på andre anlæg.

| Kode | Betydning |
|---|---|
| `V_operation_status` = 2 | Auto (drejeknap på auto, følger tidsprogram) |
| `V_operation_status` = 1 | Manuel (drejeknap fast på dag, nat eller frost) |
| `V_tempera_niveau` = 3 | Dag (sol) |
| `V_tempera_niveau` = 2 | Nat (måne) |
| `V_tempera_niveau` = 1 | Frostsikring (iskrystal) |

Andre værdier vises som "kode N – betydning ikke bekræftet".

### Ferietilstand

| Handling | Kommando til anlægget |
|---|---|
| Start | `ht_netclient.py -b frost` (FW120 går på frostsikring) |
| Afslut | `ht_netclient.py -b auto` (FW120 følger tidsprogram igen) |

- Dashboardet **ændrer ikke temperaturen**. Frostsikringens temperatur er indstillet på selve FW120, og `holiday_temp` er kun en tekst i dashboardet.
- **Start nu** sender kommandoen med det samme. Sluttidspunkt er valgfrit. Uden et sluttidspunkt står anlægget på frostsikring, til du trykker **Afslut**.
- **Planlæg start** gemmer planen i `ht_control_state.json`. En baggrundstråd tjekker hvert 30. sekund, sender `-b frost` ved starttidspunktet og `-b auto` ved sluttidspunktet. Planen overlever en genstart af Pi'en.
- Fejler en **planlagt** kommando, prøver dashboardet igen efter 5 minutter. Er dashboardet nede ved starttidspunktet, sendes kommandoen først, når det kører igen. Fejler *Start nu* eller *Afslut*, vises fejlen, og du kan trykke igen.
- Er sluttidspunktet passeret, før en planlagt start er nået, ryddes planen uden at sende noget. **Annullér plan** sender heller ikke noget til anlægget.
- Boksen "FW120 viser nu: Frostsikring ✓" er FW120's egen melding. Det kan tage et par minutter, før den skifter.
- Alle sendte kommandoer logges i `ht_control.log`.

## Sikkerhed

Dashboardet er lavet til dit **lokale netværk**.

- Siden bruger almindelig HTTP uden kryptering, så PIN'en sendes i klartekst. **Åbn ikke porten mod internettet.**
- Kun to faste kommandoer (`-b frost` og `-b auto`) kan sendes. Browseren kan ikke sende egen tekst til `ht_netclient`.
- Efter 5 forkerte PIN-forsøg fra samme adresse låses ferietilstand i 5 minutter.
- Uden `control_pin` kan der slet ikke sendes kommandoer.
- `ht_dashboard.json` indeholder din PIN. Den ligger i `.gitignore`, og du bør give den rettigheder med `chmod 600`.

## Fejlfinding

| Symptom | Årsag og løsning |
|---|---|
| Banneret "Data er ikke friske" | RRD-filerne opdateres ikke. Tjek `systemctl status ht_proxy ht_collgate` og `journalctl -u ht_collgate -n 30 --no-pager`. Tjek også at ht_piduino sidder korrekt, og at den serielle konsol er slået fra |
| `Fejl: rrdtool: …` | `rrdtool` er ikke installeret (`sudo apt-get install rrdtool`), eller `rrd_dir` peger på en forkert mappe. Kør `python3 ht_dashboard.py discover` |
| Siden viser ingen FW120-bokse | `heizkreis1.rrd` mangler eller har ingen data. Tjek `rrdtool lastupdate …heizkreis1.rrd`. FW120 skal være tilsluttet bussen |
| Rumtemperaturen viser en forkert værdi | `T_ist_HK` er FW120's egen føler. Sidder FW120 i selve fyret, viser den fyrets interne temperatur og ikke rumtemperaturen |
| Ferietilstand er slået fra | `control_pin` er tom i `ht_dashboard.json`. Sæt en PIN og genstart tjenesten |
| "FEJL fra ht_netclient" | Sti til `ht_netclient.py` er forkert (`netclient`), eller `ht_proxy` kører ikke. `ht_netclient.py` skriver sin hjælpetekst ved hver kørsel, så et langt svar er normalt |
| Kommandoen virker ikke, og FW120 ændrer sig ikke | Vent 2-3 minutter. Hjælper det ikke, så test kommandoen i terminalen (trin 7). HT3's forfatter nævner, at regulatorens type og fremstillingsdato afgør, om styring er mulig, og en bruger med en anden regulator kunne ikke ændre noget via `ht_netclient` ([forum](https://forum.fhem.de/index.php?topic=19445.255)) |
| Graferne er tomme | Historikken starter, første gang dashboardet kører, og gemmer ét punkt i minuttet |
| Klokkeslæt er forkerte | Pi'ens tidszone er forkert: `sudo timedatectl set-timezone Europe/Copenhagen` |
| Porten er optaget | Sæt `port` til en anden værdi i `ht_dashboard.json` |

### `ht_proxy` går ned, når `ht_netclient` tilslutter

I min installation stoppede tråden `portread_Thread` i `ht_proxy` med `RuntimeError: dictionary changed size during iteration` i `lib/ht_proxy_if.py`, da `ht_netclient` tilsluttede. Tjenesten stod stadig som `active (running)`. Jeg rettede det ved at løbe over en kopi af klientlisten. Tjek først, at linjen er den samme hos dig (linjenummeret kan afvige):

```bash
cd ~/hometop_HT3/HT3/sw/lib
cp ht_proxy_if.py ht_proxy_if.py.bak
grep -n "_txqueue.items()" ht_proxy_if.py
```

Hvis linjen er `for clientQueue in _ClientHandler._txqueue.items():`, så erstat `_txqueue.items()` med `list(_ClientHandler._txqueue.items())` og genstart `ht_proxy` og `ht_collgate`. Ændringen ligger kun i din lokale kopi af HT3, så et senere `git pull` i HT3 kan give en konflikt.

## Kendte begrænsninger

- Afprøvet med **én** kombination: Heatronic 3, FW120 (kreds 1), ht_piduino og Raspberry Pi 1 Model B. Andre regulatorer kan sende andre felter eller kan ikke styres via `ht_netclient`.
- Jeg har kun data fra **varmekreds 1**. Kredse uden data vises ikke. Flere kredse med data er ikke afprøvet.
- **Ingen gas- eller elforbrug.** De findes ikke på bussen.
- Kun ferietilstand kan styres fra dashboardet. `ht_netclient` understøtter flere driftsarter og varmtvandsindstillinger, men de er ikke koblet på.
- Tidsprogram, dag-/nattemperaturer og FW120's eget ferieprogram vises ikke, da de ikke findes i de felter, jeg har set.
- Planlagt start og automatisk slut virker kun, mens dashboardet kører.
- Alle tidspunkter er Pi'ens lokale tid.
- Dashboardet er på dansk.

## Krediteringer og licens

- **[hometop_HT3](https://github.com/norberts1/hometop_HT3)** af norberts1 (GPL-3.0) står for al kommunikation med varmeanlægget. Dashboardet kalder kun `rrdtool` og `ht_netclient.py` som eksterne programmer.
- Dette er et privat projekt og ikke et officielt projekt fra Bosch, Junkers eller HT3.
- **Brug på eget ansvar.** Ferietilstand sender kommandoer til dit varmeanlæg. Afprøv den som beskrevet i trin 7, og sørg for, at huset ikke kan fryse, hvis kommandoerne ikke virker.

### Licens

Dashboardet er udgivet under **GNU General Public License, version 3** (GPL-3.0), som er samme licens som [hometop_HT3](https://github.com/norberts1/hometop_HT3). Den fulde tekst står i [LICENSE](LICENSE).

```text
Heatronic Dashboard
Copyright (C) 2026 DuckAvenger

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.
```

I praksis betyder det, at du frit må bruge, ændre og dele dashboardet, men at en ændret version, du deler videre, også skal udgives under GPL-3.0 med kildekoden. Programmet leveres uden nogen form for garanti. Det er en kort beskrivelse og ikke juridisk rådgivning.
