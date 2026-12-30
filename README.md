# Heatronic Dashboard

Et lille webdashboard til en **Junkers/Bosch Heatronic**-varmekedel med **FW120**-regulator, bygget oven på [hometop_HT3](https://github.com/norberts1/hometop_HT3) og kørende på en Raspberry Pi. Det viser temperaturer, drift og FW120's status på telefon og computer og kan sætte anlægget i **ferietilstand** (frostsikring og lavere varmtvandstemperatur) med det samme eller på et planlagt tidspunkt.

[![Licens: GPL-3.0](https://img.shields.io/badge/licens-GPL--3.0-blue.svg)](LICENSE)
[![Bygger på hometop_HT3](https://img.shields.io/badge/bygger%20p%C3%A5-hometop__HT3-orange.svg)](https://github.com/norberts1/hometop_HT3)

> **Bygger på [hometop_HT3](https://github.com/norberts1/hometop_HT3).** Dashboardet kan ikke bruges uden det projekt: HT3 læser busdata fra varmeanlægget og gemmer dem i RRD-filer, som dashboardet viser, og HT3's `ht_netclient.py` sender kommandoerne til ferietilstand. Se [Bygger på hometop_HT3](#bygger-på-hometop_ht3).

> **Ferietilstand sætter FW120 i NetCom-mode.** Regulatoren viser *NETCOM AKTIV* og *NC*, og efter ferien skal du svare **Ja** til *Afbryd driftsart Netcom?* på selve FW120. Dashboardet kan ikke se NetCom. Se [NetCom-mode](#netcom-mode).

> **Vil du bruge ferietilstand, så læs [trin 7a](#7-ret-ht_proxy-og-afprøv-ferietilstand-før-du-stoler-på-den).** `ht_proxy` kan i HT3's egen version holde op med at levere data, første gang `ht_netclient` tilslutter, og så kan hverken dashboardet eller du se, om en kommando er nået frem.

- [Indledning](#indledning)
- [Bygger på hometop_HT3](#bygger-på-hometop_ht3)
- [Funktioner](#funktioner)
- [Forudsætninger](#forudsætninger)
- [Screendumps](#screendumps)
- [Installation](#installation)
- [Konfiguration](#konfiguration)
- [Sådan virker det](#sådan-virker-det)
- [NetCom-mode](#netcom-mode)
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
| `ht_netclient.py` | Sender `-b frost` og `-b auto` til anlægget (ferietilstand) og `-dhw_temp` til varmt vand |
| ht_piduino / ht_pitiny | Kort, der kan både modtage og sende på bussen. HT3's README beskriver dem og de øvrige kort |

Dashboardet har **samme licens som HT3 (GPL-3.0)**. Det **indeholder ikke HT3's kode** og ændrer den ikke. Det læser kun de filer, HT3 skriver, og kalder `rrdtool` og `ht_netclient.py` som selvstændige programmer. Al hjælp til hardware, installation og selve kommunikationen med anlægget finder du i HT3's egen dokumentation og forum.

Dette projekt er privat og er ikke tilknyttet HT3's forfatter, Bosch eller Junkers. Fejl i dashboardet skal ikke meldes til HT3.

## Funktioner

**Fanen Oversigt**
- Temperaturer: udetemperatur, rumtemperatur, fremløbstemperatur og varmt vand. Den målte værdi står stort, og den indstillede værdi står som en farvet pille i samme boks. Retur, ΔT og blandeventil vises, hvis anlægget sender dem.
- Status: driftsstatus (Auto/Manuel) og temperaturniveau (Dag/Nat/Frostsikring) fra FW120 samt **flammen** (tændt/slukket) fra fyret.
- Ferietilstand: **Start nu** eller **Planlæg start**, valgfrit sluttidspunkt og **Afslut**. Varmen sættes på frostsikring, og **varmt vand kan sænkes samtidig** (et afkrydsningsfelt) og sættes tilbage ved slut.
- **Kontrol i stedet for tillid:** Dashboardet siger kun, at en kommando er *sendt*, og sammenligner derefter med FW120's egen melding: Frostsikring efter start og Auto efter afslutning. Mangler bekræftelsen, står der hvorfor, og du kan **sende afslutningen igen**. Stopper HT3's data omkring en kommando, får du en rød advarsel. **NetCom kan dashboardet ikke se**, så efter afslutning bliver du bedt om at kigge på FW120's display ([NetCom-mode](#netcom-mode)).
- **Alder på data:** Er data gamle, vises et banner med alderen (fx "3 t. 20 min." eller "1256 dage"), og de berørte bokse bliver nedtonede med en mærkat. Se [Banneret "Data er ikke friske"](#banneret-data-er-ikke-friske).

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
| Rigtigt klokkeslæt | Pi'en skal kende tiden (NTP). En Raspberry Pi 1 har intet batteriur |
| Rettelse i `ht_proxy` (kun til ferietilstand) | Se [trin 7a](#7-ret-ht_proxy-og-afprøv-ferietilstand-før-du-stoler-på-den) |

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

![Oversigt med temperaturer, status og ferietilstand](docs/screenshots/oversigt.png)

### Ferietilstand

Aktiv, med frostsikring og sænket varmt vand. FW120 har meldt tilbage, at den står på frostsikring (✓). For varmt vand står der kun, at kommandoen er sendt, for det kan dashboardet ikke kontrollere:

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
    <td><img src="docs/screenshots/mobil-lys.png" alt="Mobilvisning, lyst tema" width="260"></td>
    <td><img src="docs/screenshots/mobil-moerk.png" alt="Mobilvisning, mørkt tema" width="260"></td>
    <td><img src="docs/screenshots/mobil-ferietilstand.png" alt="Ferietilstand på mobil" width="260"></td>
  </tr>
</table>

## Installation

Der er syv trin. Trin 1 kan springes over, hvis HT3 allerede kører og leverer friske data.

### 1. Installér og start hometop_HT3

Følg installationsvejledningen i [HT3-projektets repository](https://github.com/norberts1/hometop_HT3), da den afhænger af dit kort og din Pi. Rækkefølgen herunder er vigtig, især på en Pi 1:

> **Alle genstarter skal ske, før du opretter databaserne og starter tjenesterne.** Genstarter du Pi'en, mens HT3 bygger sine databaser op for første gang, kan skrivningen blive afbrudt. Se [Banneret "Data er ikke friske"](#banneret-data-er-ikke-friske).

**1a. Pakker, rettigheder og HT3**

```bash
sudo apt-get update
sudo apt-get install -y git python3 python3-serial python3-setuptools rrdtool
sudo adduser "$USER" dialout
git clone https://github.com/norberts1/hometop_HT3.git ~/hometop_HT3
```

**1b. Frigør den serielle port og genstart nu**

```bash
sudo raspi-config
```

Vælg *Interface Options → Serial Port*, svar **Nej** til login shell over seriel og **Ja** til seriel hardware. Afslut, genstart Pi'en med `sudo reboot`, og log ind igen. Det er den **sidste genstart** i installationen.

**1c. Opret databaserne**

Følg HT3's vejledning for opsætning og for at oprette databaserne (programmet `create_databases.py`). HT3 skal gemme i **RRD**, som er HT3's standard. Kør programmet i den `sw`-mappe, som `ht_proxy` og `ht_collgate` kommer til at starte fra, hos mig `~/hometop_HT3/HT3/sw`. Har du flere HT3-mapper på Pi'en (for eksempel en gammel kopi), så tjek, at du bruger den rigtige.

Kør `create_databases.py` **kun én gang**. Kører du det igen, kan filerne blive oprettet forfra.

**1d. Start `ht_proxy` og `ht_collgate`**

<details>
<summary>Start dem automatisk ved opstart (systemd)</summary>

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

**1e. Vent, til der er friske data**

Lige efter at databaserne er oprettet, står RRD-filerne med et tidspunkt i fortiden (hos mig 22. juli 2023). Den første opdatering af hver fil skal indhente det hul. På en Pi 1 tog det hos mig **cirka en halv time**, og imens kan `rrdtool` svare `could not lock RRD`. **Genstart ikke, kør ikke `create_databases.py` igen, og slet ingen filer imens.**

Tjek med denne kommando, som kun læser. Den er færdig, når `heizgeraet` får et nyt tidspunkt hvert minut:

```bash
D=~/hometop_HT3/HT3/sw/var/databases
chk(){ r=$(timeout 20 rrdtool lastupdate "$1" 2>&1 | tail -1); case "$r" in ERROR*|"") echo "låst";; *) date -d "@${r%%:*}" '+%F %T';; esac; }
date '+nu: %F %T'
for f in heizgeraet heizkreis1 warmwasser; do printf '%-12s %s\n' $f "$(chk $D/HT3_db_rrd_$f.rrd)"; done
```

Gå først videre til trin 2, når `heizgeraet` har dagens tidspunkt.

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

Kommandoen skriver de rå felter fra RRD-filerne og alderen på dem og viser, om ferietilstand er slået til. Se efter, at *Seneste opdatering* er få sekunder gammel:

```text
Kilde: /home/pi/hometop_HT3/HT3/sw/var/databases/HT3_db_rrd_heizgeraet.rrd
Seneste opdatering: 2026-12-21 08:20:08 (3 sek. siden)

heizgeraet:
  T_vorlauf_soll       43.0
  T_vorlauf_ist        43.4
  ...
```

Står der `ADVARSEL: data er ikke friske`, eller får du en fejl fra `rrdtool`, så se [Fejlfinding](#fejlfinding).

### 4. Opret konfiguration (valgfrit, men nødvendigt til ferietilstand)

```bash
cp ht_dashboard.example.json ht_dashboard.json
nano ht_dashboard.json
chmod 600 ht_dashboard.json
```

Sæt en PIN, hvis du vil bruge ferietilstand. Er din normale varmtvandstemperatur ikke 50 °C, så sæt også `dhw_normal_temp`, ellers sættes varmt vand tilbage til 50 °C efter ferien:

```json
{
  "port": 8081,
  "control_pin": "vælg-en-pin",
  "dhw_normal_temp": 50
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

### 7. Ret ht_proxy og afprøv ferietilstand, før du stoler på den

Ferietilstand sender rigtige kommandoer til anlægget. Spring trinnet over, hvis du kun vil bruge dashboardet til at *se* data.

**7a. Ret `ht_proxy` (nødvendigt, før du bruger `ht_netclient`)**

I min installation holdt `ht_proxy` op med at levere data, da `ht_netclient` tilsluttede. Tråden `portread_Thread` stoppede med `RuntimeError: dictionary changed size during iteration` i `lib/ht_proxy_if.py`, mens tjenesten stadig stod som `active (running)`. Uden den rettelse kan dashboardet og du ikke se, om en kommando er nået frem, og ferietilstand kan ende med ikke at blive afsluttet. Rettelsen er lille og ligger kun i din lokale kopi af HT3.

> **En ny installation eller opdatering af HT3 (`git clone`, `git pull`) fjerner rettelsen.** Gentag trinnet bagefter.

Kommandoen retter **alle** steder, hvor `_txqueue.items()` bruges (hos mig to: linje 294 og 329 i `ht_proxy_if.py`), og kun hvis de står præcis, som jeg så dem. Den kan køres flere gange uden skade, og den laver kun sikkerhedskopien (`ht_proxy_if.py.bak`) første gang, så den oprindelige fil ikke overskrives. Jeg har ikke set resten af filen, så jeg kan ikke love, at der ikke er andre steder med samme fejl:

```bash
cd ~/hometop_HT3/HT3/sw/lib
F=ht_proxy_if.py
if grep -q "in _ClientHandler._txqueue.items()" "$F"; then
  [ -f "$F.bak" ] || cp "$F" "$F.bak"
  sed -i 's/in _ClientHandler\._txqueue\.items()/in list(_ClientHandler._txqueue.items())/' "$F"
  python3 -m py_compile "$F" && echo "Rettet."
  rm -rf __pycache__
else
  echo "Intet at rette (allerede rettet, eller linjen ser anderledes ud)."
fi
grep -n "_txqueue" "$F"
```

Kontrollér i udskriften, at der står `list(` på **hvert** sted med `.items()`. Hos mig var de øvrige forekomster af `_txqueue` en kommentar, oprettelse af køen og tilføjelse/fjernelse af en klient, og dem rørte jeg ikke.

Genstart derefter tjenesterne, **proxy først**. Gør det kun, når HT3 leverer friske data (ikke midt i en nyinstallation, se [trin 1e](#1-installér-og-start-hometop_ht3)):

```bash
sudo systemctl restart ht_proxy
sleep 5
sudo systemctl restart ht_collgate
```

> **Der kan gå flere minutter, før data kommer tilbage.** Hos mig stod `heizgeraet` stille i cirka fire minutter efter en genstart, selv om begge tjenester stod som `active (running)` og loggen var tom, og så fik den pludselig friske data igen. Dæm dig, og tjek med kommandoen i [trin 1e](#1-installér-og-start-hometop_ht3), før du antager, at noget er galt. Læs ikke direkte fra den serielle port (`cat /dev/ttyAMA0`) for at "tjekke": `ht_proxy` har porten åben, og det viser ingenting.

**Test, at rettelsen virker, uden at ændre noget.** Står FW120 allerede på Auto, ændrer `-b auto` ingenting, men den opretter den samme forbindelse som en rigtig kommando. Det er forbindelsen, der udløste fejlen. Vent, til data er friske igen, og kør:

```bash
cd ~/hometop_HT3/HT3/sw
echo n | python3 ht_netclient.py -b auto
sleep 60
journalctl -u ht_proxy --since "-3min" --no-pager | grep -c Traceback   # skal være 0
rrdtool lastupdate ~/hometop_HT3/HT3/sw/var/databases/HT3_db_rrd_heizgeraet.rrd | tail -1 | cut -d: -f1; date +%s
```

`0` og to tal med få sekunders forskel betyder, at rettelsen virker. Først derefter er det rimeligt at prøve en kommando, der ændrer varmen (trin 7b).

**7b. Varme: frostsikring**

Programmet `ht_netclient.py` stiller et spørgsmål om regulatortype, som besvares med `n` for en FW120/FR100-regulator. Programmet skriver sin hjælpetekst og afslutter uden fejlkode **uanset om noget blev sendt**, så resultatet ses først på dashboardet:

```bash
cd ~/hometop_HT3/HT3/sw
echo n | python3 ht_netclient.py -b frost
```

Vent et par minutter, og se på dashboardet: **Temperaturniveau** skal skifte til *Frostsikring*, og rumtemperaturens indstillede værdi skal falde til frostsikringsværdien. På FW120's display står der nu **NETCOM AKTIV: FROST** og **NC**. Det er forventet, se [NetCom-mode](#netcom-mode). **Tjek også, at tidsmærket øverst stadig opdateres.** Står det stille, så se [Fejlfinding](#data-stopper-efter-en-kommando). Send derefter anlægget tilbage:

```bash
echo n | python3 ht_netclient.py -b auto
```

**Driftsstatus** skal gå tilbage til *Auto*. På FW120 står der nu **NETCOM AKTIV: AUTO** og **NC**: regulatoren er stadig i NetCom-mode. Svar **Ja** til *Afbryd driftsart Netcom?* på FW120, så står uret igen uden NC. Er du i tvivl om varmen, så drej drejeknappen på FW120 til Auto.

**7c. Varmt vand (kun hvis du vil bruge det)**

Kommandoen `-dhw_temp` sætter varmtvandets temperatur til 15-60 °C. **Jeg har ikke kunnet bekræfte, at den virker på en FW120**, og dashboardet kan ikke se resultatet, så kontrollér på selve FW120's display, at temperaturen ændrer sig. Skift `15` og `50` ud med de værdier, du vil bruge:

```bash
echo n | python3 ht_netclient.py -dhw_temp 15
# kontrollér på FW120's display, og at varmtvandet ikke bliver ved med at blive varmet op
echo n | python3 ht_netclient.py -dhw_temp 50
```

Afslut altid med at sætte varmt vand tilbage til din normale temperatur. Virker kommandoen ikke, så slå varmt vand fra i ferietilstand med `"holiday_dhw": false` i `ht_dashboard.json`. Frostsikring af varmen virker så stadig.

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
| `stale_s` | `300` | Efter så mange sekunder regnes en fil for forældet: banneret vises, og boksene nedtones |
| `scheduler_s` | `30` | Hvor ofte en planlagt ferietilstand tjekkes |
| `retry_s` | `300` | Hvor længe der går, før en fejlet kommando prøves igen |
| `control_pin` | *(tom)* | PIN til ferietilstand. **Tom = ferietilstand er slået fra** |
| `netclient` | `~/hometop_HT3/HT3/sw/ht_netclient.py` | Sti til HT3's kommandoprogram |
| `netclient_stdin` | `"n\n"` | Svar på regulator-spørgsmålet |
| `netclient_timeout_s` | `30` | Tidsgrænse for en kommando |
| `holiday_temp` | `15` | **Kun visning** af frostsikringens temperatur. Selve temperaturen er indstillet på FW120 |
| `holiday_dhw` | `true` | `false` = varmt vand indgår slet ikke i ferietilstand (afkrydsningsfeltet vises ikke) |
| `holiday_dhw_temp` | `15` | Varmtvandstemperatur under ferien, 15-60 °C |
| `dhw_normal_temp` | `50` | Varmtvandstemperatur, der sættes tilbage ved slut, 15-60 °C. **Skal passe til din normale temperatur** |
| `actions` | se nedenfor | Kommandoerne bag *Start* og *Afslut* |

Standardværdien for `actions`:

```json
{
  "holiday_on":      [["-b", "frost"]],
  "holiday_off":     [["-b", "auto"]],
  "holiday_dhw_on":  [["-dhw_temp", "{dhw_holiday}"]],
  "holiday_dhw_off": [["-dhw_temp", "{dhw_normal}"]]
}
```

`{dhw_holiday}` og `{dhw_normal}` erstattes af de to temperaturer ovenfor, afrundet til hele grader. Er en af dem uden for 15-60, eller mangler en af `holiday_dhw_…`-kommandoerne, er varmt vand utilgængeligt i ferietilstand, og dashboardet siger hvorfor. Frostsikring af varmen virker uændret.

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
| Flamme (også på fanen Oversigt), motor, pumper | `heizgeraet` | `V_brenner_flamme`, `V_brenner_motor`, `V_heizungs_pumpe`, `V_speicher_pumpe`, `V_zirkula_pumpe` |
| Modulation, tryk, tællere | `heizgeraet` | `V_leistung`, `V_pressure`, `C_*` |

Felter uden værdi (`U` i RRD) skjules. Retur, blandeventil og lignende temperaturer skjules også, når værdien er 0. Udetemperaturen vises derimod ved 0,0 °C, fordi det er en gyldig udetemperatur. Filerne for solfanger (`solar`) og tid (`sysdatetime`) bruges ikke.

### Friske og forældede data

Dashboardet regner en fil for **forældet**, når dens sidste opdatering er mere end `stale_s` sekunder gammel (standard 300).

- **Fyret** (`heizgeraet`) styrer banneret øverst, tidsmærket i hjørnet og Flamme-boksen.
- **FW120-boksene** (rum-, status- og niveau-boksene fra `heizkreis1`) og **varmt vand** (`warmwasser`) nedtones hver for sig og viser alderen. Det betyder, at en boks ikke kan se frisk ud, selv om dens fil er gammel.
- Er en fil **låst**, fordi HT3 skriver til den, bruger dashboardet de seneste kendte værdier og fortæller det i et banner.
- Forældede værdier gemmes **ikke** i grafens historik.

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
| Start, varme | `ht_netclient.py -b frost` (FW120 går på frostsikring) |
| Start, varmt vand (hvis afkrydset) | `ht_netclient.py -dhw_temp <holiday_dhw_temp>` |
| Afslut, varme | `ht_netclient.py -b auto` (FW120 følger tidsprogram igen) |
| Afslut, varmt vand (hvis det blev sænket) | `ht_netclient.py -dhw_temp <dhw_normal_temp>` |

- Dashboardet **ændrer ikke varmens frostsikringstemperatur**. Den er indstillet på selve FW120, og `holiday_temp` er kun en tekst i dashboardet.
- **Varmt vand** sænkes kun, hvis du har afkrydset "Sænk også varmt vand". Fluebenet vælges ved hver start, og valget gemmes sammen med ferietilstanden, så det er det samme valg, der gælder ved slut. Afkrydsningsfeltet vises kun, hvis varmt vand er slået til og sat korrekt op.
- **Start nu** sender kommandoerne med det samme. Sluttidspunkt er valgfrit. Uden et sluttidspunkt står anlægget på frostsikring, til du trykker **Afslut**.
- **Planlæg start** gemmer planen i `ht_control_state.json`. En baggrundstråd tjekker hvert 30. sekund, sender kommandoerne ved starttidspunktet og afslutter ved sluttidspunktet. Planen overlever en genstart af Pi'en.
- Er dashboardet nede ved starttidspunktet, sendes kommandoerne først, når det kører igen.
- Er sluttidspunktet passeret, før en planlagt start er nået, ryddes planen uden at sende noget. **Annullér plan** sender heller ikke noget til anlægget.
- Alle sendte kommandoer logges i `ht_control.log`.

#### Sendt er ikke det samme som modtaget

`ht_netclient.py` skriver sin hjælpetekst og afslutter uden fejlkode, **også når intet er nået frem til anlægget**. Derfor siger dashboardet kun, at en kommando er *sendt* ("kommando sendt, ikke bekræftet af anlægget"), og kontrollerer bagefter mod FW120's egen melding:

| Situation | Hvad dashboardet gør |
|---|---|
| Efter **Start** | "Venter på, at FW120 melder tilbage…", indtil der er en måling fra *efter* starten. Først derefter ✓ "FW120 viser nu: Frostsikring". En gammel måling giver ikke et falsk ✓ |
| Efter **Afslut** | Et kort viser "Afslutning sendt kl. …" og venter på, at FW120 melder **Auto** (✓ "bekræftet kl. …") |
| FW120 står stadig på Manuel mere end to minutter efter Afslut | Advarsel: "kommandoen ser ikke ud til at være modtaget", og knappen **Send afslutning igen** vises |
| FW120-data er forældede, eller der kommer ingen ny måling | Advarsel om, at afslutningen ikke kan bekræftes, og knappen **Send afslutning igen** vises |
| HT3 holdt op med at levere data omkring det tidspunkt, en kommando blev sendt | Rød advarsel øverst i ferietilstand-boksen, se [Data stopper efter en kommando](#data-stopper-efter-en-kommando) |

**Send afslutning igen** sender `-b auto` og, hvis varmt vand blev sænket, også `-dhw_temp <dhw_normal_temp>` en gang til. Bekræftelsen vises i 30 minutter efter en vellykket afslutning.

**Varmt vand kan ikke kontrolleres.** Feltet `T_soll` i varmtvandsfilen blandes af HT3 med andre sætpunkter, så dashboardet kan ikke se, om `-dhw_temp` virkede. Der står kun, at kommandoen er sendt. Kontrollér på FW120's display.

#### Rækkefølge og fejl

Først varmen, derefter varmt vand.

- Fejler `-b frost` ved *Start nu*, sker der intet mere, og fejlen vises.
- Fejler kun varmtvandskommandoen ved start, står varmen på frostsikring. Du får en advarsel, og dashboardet prøver varmtvandet igen hvert `retry_s`. Boksen viser "endnu ikke sænket".
- Ved slut sættes varmen tilbage først. Fejler `-b auto`, ændres intet, og varmt vand røres ikke.
- Fejler tilbagestillingen af varmt vand ved slut, står varmen på automatik, men varmt vand er stadig sænket. Ferietilstanden vises som "Afslutter", og dashboardet prøver igen. **Tjek varmtvandet på FW120, hvis det varer ved.**

## NetCom-mode

Det her har jeg set på min egen FW120. Jeg har ikke fundet det beskrevet i en manual, og jeg ved ikke, om det er det samme på andre regulatorer.

**Hvad det er.** `ht_netclient.py` melder sig på bussen som et *NetCom-modem* (i HT3's kode er klienttypen `DT_MODEM`, og busenhed 189 hedder "Modem(MBLAN/NetCom)"). Docstringen til `set_betriebsart` i `ht_yanetcom.py` siger det direkte: *"As result, the display on regulator (FWxyz) will show 'NC'. This means 'NetCom-mode'."* Hver gang en driftsart ændres med `-b`, viser FW120 derfor **NETCOM AKTIV: …** og **NC** i stedet for uret.

**Det, jeg har set på displayet:**

| Kommando | FW120 stod på | Displayet viste |
|---|---|---|
| `-b frost` | Normal drift (uret, Auto) | **NETCOM AKTIV: FROST** og NC |
| `-b auto` | NetCom Frost | **NETCOM AKTIV: AUTO** og NC |
| `-b auto` | Normal drift (uret, Auto) | Ingen NC (det er set en gang) |
| Svar **Ja** til *Afbryd driftsart Netcom?* | NetCom (Frost eller Auto) | Uret er tilbage, ingen NC |

**Konsekvenser:**

- **`-b auto` afslutter ikke NetCom.** Efter en ferie står FW120 på *NETCOM AKTIV: AUTO*. Varmen er på Auto, men regulatoren er stadig i NetCom-mode. Jeg ved ikke, om den i den tilstand følger sit eget tidsprogram på samme måde som normalt. Kig på **Temperaturniveau** i dashboardet ved det næste skiftetidspunkt (fx Dag → Nat) for at se, om det skifter.
- **Du afslutter NetCom på FW120.** Drej på knappen, så dialogen *Afbryd driftsart Netcom?* kommer frem, vælg **Ja**, og tryk ok. Efter det står uret igen, og NC er væk. Det virkede hos mig.
- **Dashboardet kan ikke se NetCom.** Jeg har sammenlignet alle felter i `heizkreis1`-filen (`V_betriebs_art`, `V_operation_status`, `V_tempera_niveau` m.fl.) før og efter Ja, og de var ens. Jeg har også optaget busdata med `ht_binlogclient.py`: besked 357 (heizkreis 1) er **byte for byte identisk** i normal drift med drejeknappen på Auto og i NetCom Auto. Derfor kan dashboardet hverken bekræfte, at NetCom er startet, eller at det er afsluttet. Det siger kun, hvad FW120 melder om driftsart og temperaturniveau.
- **Der findes ingen kommando i HT3 til at afslutte NetCom.** `ht_netclient.py` har kun `-t`, `-tmod`, `-b`, `-hc`, `-dhw_…`, `-ht_adr`, `-ht_rst` og `-version`, og `set_betriebsart` sender kun værdierne 1-4 (frost, sparen, heizen, auto). I optagelsen sendte regulatoren ikke nogen besked, jeg kunne se, da jeg svarede Ja. Jeg har **ikke** forsøgt at skrive andre værdier til bussen. Felterne ved siden af driftsarten er dine temperaturindstillinger, og jeg ved ikke, hvad en gættet værdi ville gøre. Prøv ikke `-ht_rst` eller `-ht_adr` for at komme af med NetCom.

**Hvad dashboardet gør:**

- Efter **Start**: "FW120 viser Frostsikring ✓. NC på displayet er forventet og normalt."
- Efter **Afslut**: Et kort med et spørgsmålstegn i stedet for et grønt flueben: "FW120 melder Auto. Kig på FW120's display: står der NC eller NETCOM AKTIV, er regulatoren stadig i NetCom-mode. Svar Ja…" Kortet står i to timer.
- Bekræftelsesdialogen og beskeden efter Afslut minder om det samme.

Sådan ser kortet ud efter Afslut. FW120 melder *Auto*, men dashboardet kan ikke se, om regulatoren stadig er i NetCom-mode, så det beder dig kigge på displayet:

![Kort efter Afslut: tjek FW120's display for NC](docs/screenshots/netcom-efter-afslut.png)

**Vil du undgå NetCom helt**, kan du bruge FW120's eget ferieprogram i regulatorens menu. Det er regulatorens egen funktion og går ikke gennem `ht_netclient`, så den sætter ikke NetCom. Jeg har ikke afprøvet det, og dashboardet kan ikke starte det. Jeg ved ikke, om det også sænker varmtvandet.

## Sikkerhed

Dashboardet er lavet til dit **lokale netværk**.

- Siden bruger almindelig HTTP uden kryptering, så PIN'en sendes i klartekst. **Åbn ikke porten mod internettet.**
- Kun de fire faste kommandoer i `actions` kan sendes. Browseren kan ikke sende egen tekst til `ht_netclient`. Temperaturerne kommer fra `ht_dashboard.json`, valideres til hele tal mellem 15 og 60, og kan ikke ændres fra browseren.
- Efter 5 forkerte PIN-forsøg fra samme adresse låses ferietilstand i 5 minutter.
- Uden `control_pin` kan der slet ikke sendes kommandoer.
- `ht_dashboard.json` indeholder din PIN. Den ligger i `.gitignore`, og du bør give den rettigheder med `chmod 600`.

## Fejlfinding

| Symptom | Årsag og løsning |
|---|---|
| Banneret "Data er ikke friske" | Se [næste afsnit](#banneret-data-er-ikke-friske). Lige efter en installation eller en genstart er det normalt og går over af sig selv |
| FW120 viser NETCOM AKTIV / NC | Forventet efter en kommando med `ht_netclient`. Svar **Ja** til *Afbryd driftsart Netcom?* på FW120. Se [NetCom-mode](#netcom-mode) |
| Data stopper, efter jeg har sendt en kommando | Se [Data stopper efter en kommando](#data-stopper-efter-en-kommando) |
| "Afslutning sendt", men FW120 står stadig på Manuel | Kommandoen er ikke nået frem. Tryk **Send afslutning igen**, eller drej FW120's drejeknap til Auto. Tjek derefter [Data stopper efter en kommando](#data-stopper-efter-en-kommando) |
| "Filen kan ikke læses lige nu" eller `rrdtool: ERROR: could not lock RRD` | HT3 skriver til filen lige nu (normalt lige efter en installation). Dashboardet viser de seneste kendte værdier og prøver igen. Vent |
| "Kan ikke læse data lige nu" | Dashboardet har ingen tidligere værdier at vise og kan ikke læse filen. Samme årsager som ovenfor, eller `rrdtool` mangler (`sudo apt-get install rrdtool`), eller `rrd_dir` peger på en forkert mappe. Kør `python3 ht_dashboard.py discover` |
| Siden viser ingen FW120-bokse | `heizkreis1.rrd` mangler eller har ingen data. Tjek `rrdtool lastupdate …heizkreis1.rrd`. FW120 skal være tilsluttet bussen |
| Rumtemperaturen viser en forkert værdi | `T_ist_HK` er FW120's egen føler. Sidder FW120 i selve fyret, viser den fyrets interne temperatur og ikke rumtemperaturen |
| Ferietilstand er slået fra | `control_pin` er tom i `ht_dashboard.json`. Sæt en PIN og genstart tjenesten |
| Afkrydsningsfeltet "Sænk også varmt vand" mangler | `holiday_dhw` er `false`, en af temperaturerne er uden for 15-60, eller en `holiday_dhw_…`-kommando mangler i `actions`. `python3 ht_dashboard.py discover` og `journalctl -u ht_dashboard` fortæller hvorfor |
| "Varmt vand kunne IKKE sænkes" / "…sættes tilbage" | `ht_netclient -dhw_temp` fejlede. Se svaret under "Vis svar fra ht_netclient". Prøv kommandoen i terminalen (trin 7c). Dashboardet prøver igen hvert `retry_s`. Står varmtvandet forkert, så sæt det på FW120 eller med `echo n \| python3 ht_netclient.py -dhw_temp <grader>` |
| Varmt vand har den forkerte temperatur efter ferien | `dhw_normal_temp` passer ikke til din normale indstilling. Ret den i `ht_dashboard.json`, genstart tjenesten, og sæt temperaturen rigtigt på FW120 |
| "FEJL fra ht_netclient" | Sti til `ht_netclient.py` er forkert (`netclient`), eller `ht_proxy` kører ikke. `ht_netclient.py` skriver sin hjælpetekst ved hver kørsel, så et langt svar er normalt |
| Kommandoen virker ikke, og FW120 ændrer sig ikke | Vent 2-3 minutter. Hjælper det ikke, så test kommandoen i terminalen (trin 7b). HT3's forfatter nævner, at regulatorens type og fremstillingsdato afgør, om styring er mulig, og en bruger med en anden regulator kunne ikke ændre noget via `ht_netclient` ([forum](https://forum.fhem.de/index.php?topic=19445.255)) |
| Graferne er tomme | Historikken starter, første gang dashboardet kører, og gemmer ét punkt i minuttet |
| Klokkeslæt er forkerte | Pi'ens tidszone er forkert: `sudo timedatectl set-timezone Europe/Copenhagen` |
| Porten er optaget | Sæt `port` til en anden værdi i `ht_dashboard.json` |

### Data stopper efter en kommando

![Rød advarsel og nedtonede bokse, når HT3's data stopper omkring en kommando](docs/screenshots/ht3-stoppet.png)

Billedet viser det, jeg selv oplevede: tidsmærket øverst stod stille, boksene blev nedtonede ("forældet · 6 min."), og FW120 viste stadig Manuel/Frostsikring, fordi det var **gamle tal**. Dashboardet siger nu tydeligt, at det ikke kan se, om en kommando nåede frem.

**Hvis du er i tvivl om varmen: drej drejeknappen på FW120 til Auto.** Så er varmen sikret, uanset hvad HT3 gør. Tjek derefter varmtvandsindstillingen på FW120's display.

Mulig årsag, som jeg kender fra min installation: `ht_proxy` holdt op med at læse busdata, da `ht_netclient` tilsluttede (se [trin 7a](#7-ret-ht_proxy-og-afprøv-ferietilstand-før-du-stoler-på-den)). Se efter i loggen. Kommandoen ændrer ingenting:

```bash
systemctl status ht_proxy ht_collgate --no-pager | grep -E "●|Active"
journalctl -u ht_proxy --since "1 hour ago" --no-pager | grep -B3 -A12 Traceback
grep -n "_txqueue.items()" ~/hometop_HT3/HT3/sw/lib/ht_proxy_if.py   # hver linje skal indeholde list(
```

- Står der `RuntimeError: dictionary changed size during iteration`, eller mangler `list(` i en af linjerne fra `grep` (hos mig var der to), så følg [trin 7a](#7-ret-ht_proxy-og-afprøv-ferietilstand-før-du-stoler-på-den) og genstart tjenesterne (proxy først). Efter genstarten kan der gå flere minutter, før data kommer tilbage.
- Er der ingen `Traceback`, kan årsagen være en anden, for eksempel at Pi'en er overbelastet. Tjek `uptime` og `top`, og vent et par minutter.
- Kommer der friske data igen, så tryk **Send afslutning igen**, hvis ferietilstanden skulle være slut, og kontrollér, at FW120 går på Auto.

Dashboardet viser den røde advarsel, når HT3's sidste opdatering ligger inden for få minutter af en sendt kommando, og der siden ikke er kommet nye data.

### Banneret "Data er ikke friske"

![Banner og nedtonede bokse, når data er forældede](docs/screenshots/data-ikke-friske.png)

Banneret betyder, at fyrets RRD-fil ikke er opdateret inden for `stale_s` sekunder. Tallet i banneret er filens alder. Følg listen nedefra og op:

**1. Er tallet meget stort (år)?** Så er Pi'ens ur forkert, eller HT3's databaser er lige blevet oprettet på ny. Tjek uret:

```bash
timedatectl          # "System clock synchronized: yes" og rigtig dato
```

**2. Kører tjenesterne?**

```bash
systemctl status ht_proxy ht_collgate --no-pager | grep -E "●|Active"
journalctl -u ht_collgate -n 30 --no-pager
```

Tjek også at ht_piduino sidder korrekt, og at den serielle konsol er slået fra.

**3. Er HT3 lige installeret, eller er Pi'en lige genstartet?** Så er det formentlig HT3, der skal indhente tiden, og det kan tage lang tid på en Pi 1. Sådan så det ud hos mig efter en nyinstallation:

- Alle RRD-filer stod med samme sidste opdatering (22. juli 2023, 06:16:40), og dashboardet viste "1256 dage" (omkring 1,8 millioner minutter).
- `rrdtool lastupdate` svarede `could not lock RRD` på skift for hver fil, mens den blev opdateret. Filerne fik dagens tid én ad gangen, med flere minutter imellem.
- Efter cirka en halv time fik `heizgeraet` et nyt tidspunkt hvert minut, og banneret forsvandt af sig selv. Pi'en var imens næsten fuldt belastet (`top` viste høj load og en `perl`-proces, som HT3 bruger til at skrive RRD-filerne).
- Det er min tolkning, at den første opdatering af en ny fil skal springe fra det gamle starttidspunkt til nu, og at det er det, der tager tid. Det er ikke bekræftet i HT3's dokumentation.

Det skal du gøre, mens HT3 arbejder:

- **Vent.** Tjek med kommandoen i [trin 1e](#1-installér-og-start-hometop_ht3) hvert tiende minut.
- **Genstart ikke Pi'en**, og stop ikke `ht_proxy` eller `ht_collgate`. En genstart midt i opbygningen kan afbryde en skrivning. Hos mig stoppede en midlertidig fil (`HT3_db_rrd_solar.rrd` efterfulgt af tilfældige tegn) lige før en genstart.
- **Kør ikke `create_databases.py` igen**, og slet ingen filer i databasemappen. Det kan starte opbygningen forfra.
- Du kan stoppe dashboardet imens (`sudo systemctl stop ht_dashboard`) for at skåne Pi'en. Dets egen historik i `ht_dashboard.sqlite` påvirkes ikke.

Dashboardet gemmer ikke forældede værdier i grafen. Der kommer derfor et hul i grafen for perioden, men historikken før er intakt.

## Kendte begrænsninger

- Afprøvet med **én** kombination: Heatronic 3, FW120 (kreds 1), ht_piduino og Raspberry Pi 1 Model B. Andre regulatorer kan sende andre felter eller kan ikke styres via `ht_netclient`.
- **`ht_netclient` bekræfter ikke, at en kommando er nået frem.** Dashboardet sammenligner derfor med FW120's egen melding (se [Sendt er ikke det samme som modtaget](#sendt-er-ikke-det-samme-som-modtaget)). Stopper HT3's data omkring kommandoen, kan det ikke bekræftes, og du skal selv kontrollere varmen på FW120.
- **NetCom-mode afsluttes ikke af HT3.** `-b auto` efterlader FW120 i *NETCOM AKTIV: AUTO*, og du skal svare Ja på regulatoren. Dashboardet kan ikke se NetCom ([NetCom-mode](#netcom-mode)). Jeg har ikke afprøvet, om regulatoren i NetCom Auto følger sit tidsprogram på samme måde som normalt.
- **Rettelsen til `ht_proxy` (trin 7a) ligger uden for dette projekt** og forsvinder ved en ny installation eller opdatering af HT3. Hos mig var der to steder med fejlen (linje 294 og 329), og trin 7a retter begge. Jeg har ikke set resten af `ht_proxy_if.py` og kan ikke love, at der ikke er flere.
- **Varmt vand i ferietilstand (`-dhw_temp`) er ikke afprøvet på en FW120.** Kommandoen findes i `ht_netclient`'s hjælp med et område på 15-60 °C, men jeg har ikke bekræftet, hvad den gør på regulatoren. Test den (trin 7c), før du bruger den.
- Dashboardet kan **ikke kontrollere**, at varmtvandstemperaturen er ændret. Feltet `T_soll` i varmtvandsfilen blandes af HT3 med andre sætpunkter og kan skifte værdi uden sammenhæng med din indstilling. Kontrollér på FW120's display.
- Tilbagestillingen af varmt vand bruger `dhw_normal_temp` fra konfigurationen. Dashboardet læser ikke din oprindelige indstilling fra anlægget. Er `dhw_normal_temp` forkert, får du en forkert temperatur efter ferien.
- Er dashboardets tilstandsfil (`ht_control_state.json`) slettet, mens ferietilstanden var aktiv, ved dashboardet ikke, at varmt vand blev sænket, og *Afslut* sender kun `-b auto`. Sæt så varmt vand tilbage på FW120.
- Jeg har kun data fra **varmekreds 1**. Kredse uden data vises ikke. Flere kredse med data er ikke afprøvet.
- **Ingen gas- eller elforbrug.** De findes ikke på bussen.
- Kun ferietilstand kan styres fra dashboardet. `ht_netclient` understøtter flere driftsarter og varmtvandsindstillinger, men de er ikke koblet på.
- Tidsprogram, dag-/nattemperaturer og FW120's eget ferieprogram vises ikke, da de ikke findes i de felter, jeg har set.
- Alderen tjekkes for fyret, FW120's varmekredse og varmt vand. Solfanger- og tidsfilerne indgår ikke.
- Planlagt start og automatisk slut virker kun, mens dashboardet kører.
- Alle tidspunkter er Pi'ens lokale tid.
- Dashboardet er på dansk.

## Krediteringer og licens

- **[hometop_HT3](https://github.com/norberts1/hometop_HT3)** af norberts1 (GPL-3.0) står for al kommunikation med varmeanlægget. Dashboardet kalder kun `rrdtool` og `ht_netclient.py` som eksterne programmer.
- Dette er et privat projekt og ikke et officielt projekt fra Bosch, Junkers eller HT3.
- **Brug på eget ansvar.** Ferietilstand sender kommandoer til dit varmeanlæg. Afprøv dem som beskrevet i trin 7, og sørg for, at huset ikke kan fryse, og at du ikke står uden varmt vand, hvis kommandoerne ikke virker.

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
