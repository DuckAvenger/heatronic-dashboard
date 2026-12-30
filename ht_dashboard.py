#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Heatronic Dashboard
# Copyright (C) 2026 DuckAvenger
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# Built on hometop_HT3 (https://github.com/norberts1/hometop_HT3, GPL-3.0).
# SPDX-License-Identifier: GPL-3.0-or-later
"""
ht_dashboard.py - Dashboard for Junkers/Bosch Heatronic + FW120 (hometop_HT3)

* Laeser HT3's RRD-filer med 'rrdtool lastupdate' (kun Python 3 + rrdtool, ingen pip-pakker)
* Gemmer selv 1 raekke/minut i ht_dashboard.sqlite til graferne
* Viser KUN maalte vaerdier fra bussen - ingen estimater af gas/el
* Viser alderen paa data; foraeldede bokse nedtones. Er en RRD-fil laast (HT3 skriver), bruges seneste kendte vaerdier.
* FERIETILSTAND sender '-b frost' / '-b auto' via HT3's ht_netclient.py (kraever ht_proxy + ht_piduino)
  og kan ogsaa saenke varmt vand ('-dhw_temp'), som saettes tilbage ved slut.
  ht_netclient afslutter med fejlkode 0, ogsaa naar intet er naaet frem til anlaegget. Dashboardet siger derfor kun,
  at en kommando er SENDT, og kontrollerer bagefter mod FW120's egen melding (Auto / Frostsikring).
  Slaaet FRA indtil 'control_pin' er sat i ht_dashboard.json; kun de faste kommandoer i 'actions' kan sendes.

  python3 ht_dashboard.py discover   -> viser raa felter, alder og tolkning
  python3 ht_dashboard.py run        -> starter dashboard paa http://<pi>:8081
"""
import json, os, sys, time, sqlite3, threading, datetime, subprocess, hmac
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_FILE = os.path.join(HERE, "ht_dashboard.json")
HT3_SW = os.path.expanduser("~/hometop_HT3/HT3/sw")
DEFAULTS = {
    "rrd_dir": os.path.join(HT3_SW, "var/databases"),
    "rrd_heater": "HT3_db_rrd_heizgeraet.rrd",
    "rrd_dhw": "HT3_db_rrd_warmwasser.rrd",
    "rrd_hc_pattern": "HT3_db_rrd_heizkreis{n}.rrd",   # FW120 heizkreis 1-4
    "hc_circuits": 4,
    "db": os.path.join(HERE, "ht_dashboard.sqlite"),
    "sample_s": 15, "flush_s": 60, "stale_s": 300, "keep_days": 60, "scheduler_s": 30, "retry_s": 300,
    "host": "0.0.0.0", "port": 8081,

    # ---------------- FERIETILSTAND ----------------
    "control_pin": "",                              # TOM = ferietilstand slaaet fra
    "netclient": os.path.join(HT3_SW, "ht_netclient.py"),
    "netclient_stdin": "n\n",                       # svar paa 'Is controller-type any of CTxyz/CRxyz/CWxyz y/n ?'
    "netclient_timeout_s": 30,
    "holiday_temp": 15,                             # vises i dashboardet (FW120's frostsikring er indstillet paa FW120 selv)
    # Varmt vand i ferietilstand: saenkes med 'ht_netclient.py -dhw_temp <grader>' og saettes tilbage ved slut.
    # -dhw_temp accepterer 15-60. ADVARSEL: kommandoens virkning paa FW120 er IKKE afproevet - test den i terminalen foerst.
    "holiday_dhw": True,                            # False = varmt vand indgaar slet ikke i ferietilstand
    "holiday_dhw_temp": 15,                         # saettes under ferie
    "dhw_normal_temp": 50,                          # saettes tilbage ved slut - SKAL passe til din normale varmtvandstemperatur
    "state_file": os.path.join(HERE, "ht_control_state.json"),
    "control_log": os.path.join(HERE, "ht_control.log"),
    # Afproevet paa FW120: '-b frost' (iskrystal) og '-b auto' (drejeknap paa auto). '-dhw_temp' er IKKE afproevet.
    "actions": {
        "holiday_on": [["-b", "frost"]],
        "holiday_off": [["-b", "auto"]],
        "holiday_dhw_on": [["-dhw_temp", "{dhw_holiday}"]],
        "holiday_dhw_off": [["-dhw_temp", "{dhw_normal}"]],
    },
}
ACTION_LABELS = {                                   # de handlinger, browseren maa bede om
    "holiday_on": "Ferietilstand TIL",
    "holiday_off": "Ferietilstand FRA",
}

# kolonne i egen database -> felt i heizgeraet.rrd
HIST = [
    ("t_soll", "T_vorlauf_soll"), ("t_ist", "T_vorlauf_ist"), ("t_ret", "T_ruecklauf"),
    ("t_out", "T_aussen"), ("t_mix", "T_mischer"), ("t_hyd", "T_hyd_switch"),
    ("pressure", "V_pressure"),
    ("c_op", "C_betrieb_gesamt"), ("c_opch", "C_betrieb_heizung"),
    ("c_burn", "C_brenner_gesamt"), ("c_burnch", "C_brenner_heizung"),
]
COLS = [c for c, _ in HIST] + ["dhw", "power", "flame", "pump", "room"]   # 'room' = FW120's rumtemperatur (T_ist_HK)


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    if os.path.exists(CFG_FILE):
        with open(CFG_FILE, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if k == "actions" and isinstance(v, dict):
                cfg["actions"].update(v)            # gamle heat_/dhw_-actions ignoreres
            else:
                cfg[k] = v
    return cfg


def fnum(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def fmt_age(s):
    """Alder i sekunder -> '12 sek.', '5 min.', '3 t. 20 min.' eller '1256 dage 4 t.'"""
    s = int(max(0, s))
    if s < 90:
        return "%d sek." % s
    if s < 7200:
        return "%d min." % round(s / 60.0)
    if s < 172800:
        return "%d t. %d min." % (s // 3600, (s % 3600) // 60)
    return "%d dage %d t." % (s // 86400, (s % 86400) // 3600)


def rrd_last(path):
    out = subprocess.run(["rrdtool", "lastupdate", path], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, universal_newlines=True, timeout=10)
    if out.returncode != 0:
        raise RuntimeError("rrdtool: %s" % (out.stderr.strip() or out.stdout.strip() or "ukendt fejl"))
    lines = [l for l in out.stdout.splitlines() if l.strip()]
    names = lines[0].split()
    ts_s, vals = lines[1].split(":", 1)
    return float(ts_s), {n: (None if v.upper() == "U" else fnum(v)) for n, v in zip(names, vals.split())}


_cache = {"t": 0, "v": None}
_lock = threading.Lock()


def _with_age(v):
    now = time.time()
    out = dict(v)
    out["age"] = max(0, now - v["ts"])
    out["dhw_age"] = max(0, now - v["dhw_ts"]) if v.get("dhw_ts") else None
    return out


def read_now(cfg, max_age=4):
    """Laeser heater (+ varmt vand). Cachet kort, saa mange browsere ikke spawner mange rrdtool-kald.
    Er filen laast (HT3 skriver til den, fx lige efter en installation), bruges de seneste kendte vaerdier,
    og 'err' saettes, saa siden kan fortaelle det."""
    with _lock:
        c = _cache["v"]
        if c is not None and time.time() - _cache["t"] < max_age:
            return _with_age(c)
        try:
            ts, h = rrd_last(os.path.join(cfg["rrd_dir"], cfg["rrd_heater"]))
        except Exception as e:                                           # noqa
            if c is None:
                raise
            c = dict(c)
            c["err"] = str(e)
            _cache.update(t=time.time(), v=c)
            return _with_age(c)
        dhw_ts, dhw = None, {}
        try:
            dhw_ts, dhw = rrd_last(os.path.join(cfg["rrd_dir"], cfg["rrd_dhw"]))
        except Exception:
            if c is not None:                                            # laast/mangler: behold seneste kendte
                dhw_ts, dhw = c.get("dhw_ts"), c.get("dhw", {})
        v = {"ts": ts, "heater": h, "dhw": dhw, "dhw_ts": dhw_ts, "err": None}
        _cache.update(t=time.time(), v=v)
        return _with_age(v)


def dhw_temp(dhw):
    """Aktuel varmtvandstemperatur = foerste T_*ist*-felt der har en vaerdi."""
    for k, v in dhw.items():
        if k.startswith("T_") and "ist" in k.lower() and v is not None:
            return v
    return None


# ---------------------------------------------------------------- FW120 / heizkreis
_hc_cache, _hc_lock = {}, threading.Lock()


def _hc_out(v):
    return {"n": v["n"], "ts": v["ts"], "age": max(0, time.time() - v["ts"]), "vals": v["vals"]}


def read_hc(cfg, n, max_age=4):
    with _hc_lock:
        c = _hc_cache.get(n)
        if c and time.time() - c["t"] < max_age:
            return _hc_out(c["v"])
        try:
            ts, vals = rrd_last(os.path.join(cfg["rrd_dir"], cfg["rrd_hc_pattern"].format(n=n)))
        except Exception:
            if c:                                                        # laast: brug seneste kendte vaerdier
                c["t"] = time.time()
                return _hc_out(c["v"])
            raise
        v = {"n": n, "ts": ts, "vals": vals}
        _hc_cache[n] = {"t": time.time(), "v": v}
        return _hc_out(v)


def api_hc(cfg):
    circuits = []
    for n in range(1, int(cfg["hc_circuits"]) + 1):
        try:
            circuits.append(read_hc(cfg, n))
        except Exception as e:                                           # noqa
            circuits.append({"n": n, "err": str(e), "vals": None})
    return {"circuits": circuits, "stale_s": cfg["stale_s"]}


# ---------------------------------------------------------------- egen database
def open_db(cfg):
    con = sqlite3.connect(cfg["db"], timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS samples(ts INTEGER PRIMARY KEY, %s)" % ", ".join("%s REAL" % c for c in COLS))
    have = {r[1] for r in con.execute("PRAGMA table_info(samples)")}
    for c in COLS:                                   # opgrader en database fra en aeldre version (tilfoej manglende kolonner)
        if c not in have:
            con.execute("ALTER TABLE samples ADD COLUMN %s REAL" % c)
    con.commit()
    return con


def collector(cfg, stop):
    db = open_db(cfg)
    last_warn, last_flush, last_clean = 0, time.time(), 0
    acc = {}
    src = {"t_soll": "T_vorlauf_soll", "t_ist": "T_vorlauf_ist", "t_ret": "T_ruecklauf",
           "t_out": "T_aussen", "t_mix": "T_mischer", "t_hyd": "T_hyd_switch"}

    def reset():
        acc.clear()
        acc.update({"avg": {c: [] for c in ("t_soll", "t_ist", "t_ret", "t_out", "t_mix", "t_hyd", "dhw", "room")},
                    "power": [], "flame": [], "pump": [], "last": {}})
    reset()
    while not stop.is_set():
        t0 = time.time()
        try:
            n = read_now(cfg, max_age=0)
            room = None
            try:                                                     # FW120's rumtemperatur
                hc1 = read_hc(cfg, 1, max_age=0)
                if hc1["age"] <= cfg["stale_s"]:
                    room = hc1["vals"].get("T_ist_HK")
            except Exception:
                pass
            dhw_ok = n.get("dhw_age") is not None and n["dhw_age"] <= cfg["stale_s"]
            if n["age"] <= cfg["stale_s"]:                           # gem kun friske data
                h = n["heater"]
                for col in acc["avg"]:
                    if col == "dhw":
                        v = dhw_temp(n["dhw"]) if dhw_ok else None
                    elif col == "room":
                        v = room if room else None                   # 0 / ukendt = ingen maaling
                    else:
                        v = h.get(src[col])
                    if v is not None:
                        acc["avg"][col].append(v)
                acc["power"].append(h.get("V_leistung") or 0.0)
                acc["flame"].append(1.0 if (h.get("V_brenner_flamme") or 0) > 0 else 0.0)
                acc["pump"].append(1.0 if (h.get("V_heizungs_pumpe") or 0) > 0 else 0.0)
                for col, fld in HIST:
                    if col in ("pressure", "c_op", "c_opch", "c_burn", "c_burnch") and h.get(fld) is not None:
                        acc["last"][col] = h[fld]
        except Exception as e:                                       # noqa
            if time.time() - last_warn > 300:
                print("[collector] %s" % e, file=sys.stderr, flush=True)
                last_warn = time.time()
        if time.time() - last_flush >= cfg["flush_s"]:
            try:
                if acc["power"]:
                    avg = lambda l: (sum(l) / len(l)) if l else None
                    row = {c: avg(acc["avg"][c]) for c in acc["avg"]}
                    row.update(power=avg(acc["power"]), flame=avg(acc["flame"]), pump=avg(acc["pump"]))
                    row.update({c: acc["last"].get(c) for c in ("pressure", "c_op", "c_opch", "c_burn", "c_burnch")})
                    db.execute("INSERT OR REPLACE INTO samples(ts,%s) VALUES(?,%s)" % (",".join(COLS), ",".join("?" * len(COLS))),
                               [int(time.time())] + [row.get(c) for c in COLS])
                    db.commit()
                if time.time() - last_clean > 86400:
                    db.execute("DELETE FROM samples WHERE ts<?", (int(time.time()) - cfg["keep_days"] * 86400,))
                    db.commit()
                    last_clean = time.time()
            except Exception as e:                                   # noqa
                print("[flush] %s" % e, file=sys.stderr, flush=True)
            reset()
            last_flush = time.time()
        stop.wait(max(0.5, cfg["sample_s"] - (time.time() - t0)))


# ---------------------------------------------------------------- FERIETILSTAND
class ControlError(Exception):
    pass


_ctl_lock = threading.Lock()
_state_lock = threading.Lock()
_fail = {}          # ip -> [tidspunkter for forkert PIN]


def load_state(cfg):
    try:
        with open(cfg["state_file"], encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"holiday": None, "last": None}


def save_state(cfg, st):
    tmp = cfg["state_file"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(tmp, cfg["state_file"])


def ctl_log(cfg, msg):
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print("[control] " + line, flush=True)
    try:
        with open(cfg["control_log"], "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def control_enabled(cfg):
    return bool(str(cfg.get("control_pin") or "").strip())


def check_pin(cfg, ip, pin):
    now = time.time()
    fails = [t for t in _fail.get(ip, []) if now - t < 300]
    _fail[ip] = fails
    if len(fails) >= 5:
        raise ControlError("429|For mange forkerte forsøg - vent 5 minutter.")
    if not hmac.compare_digest(str(pin or "").encode("utf-8"), str(cfg["control_pin"]).encode("utf-8")):
        fails.append(now)
        raise ControlError("403|Forkert PIN.")


# ---- varmt vand i ferietilstand
def _temp(v, what):
    try:
        t = int(round(float(v)))
    except (TypeError, ValueError):
        raise ControlError("400|%s er ikke et tal i ht_dashboard.json." % what)
    if not 15 <= t <= 60:
        raise ControlError("400|%s skal være mellem 15 og 60 °C (grænserne for ht_netclient -dhw_temp)." % what)
    return t


def dhw_info(cfg):
    """Er varmt vand i ferietilstand slaaet til og sat korrekt op? Temperaturer valideres (15-60)."""
    info = {"available": False, "holiday": None, "normal": None, "problem": None}
    if not cfg.get("holiday_dhw"):
        return info
    a = cfg["actions"]
    if not (a.get("holiday_dhw_on") and a.get("holiday_dhw_off")):
        info["problem"] = "holiday_dhw_on/holiday_dhw_off er ikke sat op i actions"
        return info
    try:
        info["holiday"] = _temp(cfg["holiday_dhw_temp"], "holiday_dhw_temp")
        info["normal"] = _temp(cfg["dhw_normal_temp"], "dhw_normal_temp")
    except ControlError as e:
        info["problem"] = str(e).partition("|")[2]
        return info
    info["available"] = True
    return info


def _subst(cfg, a):
    s = str(a).replace("{temp}", str(cfg["holiday_temp"]))
    if "{dhw_holiday}" in s or "{dhw_normal}" in s:
        d = dhw_info(cfg)
        if not d["available"]:
            raise ControlError("400|Varmt vand er ikke sat korrekt op: %s" % (d["problem"] or "slået fra"))
        s = s.replace("{dhw_holiday}", str(d["holiday"])).replace("{dhw_normal}", str(d["normal"]))
    return s


def run_netclient(cfg, args, stdin_text, timeout):
    p = subprocess.Popen([sys.executable, cfg["netclient"]] + [str(a) for a in args],
                         stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                         cwd=os.path.dirname(cfg["netclient"]) or None)
    try:
        out, _ = p.communicate(stdin_text, timeout=timeout)
        return p.returncode, (out or "")
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
        return -9, ((out or "") + "\n[timeout efter %s sek]" % timeout)


def run_action(cfg, action):
    """Koerer alle kommandoer for en action. Returnerer (ok, output).
    ok betyder kun, at ht_netclient afsluttede uden fejlkode - IKKE at anlaegget har modtaget kommandoen."""
    cmds = cfg["actions"].get(action) or []
    if not cmds:
        raise ControlError("400|'%s' er ikke sat op i ht_dashboard.json (actions)." % action)
    if not os.path.exists(cfg["netclient"]):
        raise ControlError("500|Finder ikke ht_netclient.py: %s" % cfg["netclient"])
    outs, ok = [], True
    with _ctl_lock:
        for argv in cmds:
            args = [_subst(cfg, a) for a in argv]
            rc, out = run_netclient(cfg, args, cfg["netclient_stdin"], cfg["netclient_timeout_s"])
            outs.append("$ ht_netclient.py %s\n%s" % (" ".join(args), out.strip()))
            if rc != 0:
                ok = False
                break
            if argv is not cmds[-1]:
                time.sleep(1.5)                         # pause mellem kommandoer paa bussen
    text = "\n".join(outs)[-2500:]
    ctl_log(cfg, "%s -> %s | %s" % (action, "SENDT" if ok else "FEJL", text.replace("\n", " / ")[:400]))
    return ok, text


def _try_action(cfg, action):
    """Som run_action, men en ControlError (fx manglende ht_netclient) giver (False, besked) i stedet for en undtagelse."""
    try:
        return run_action(cfg, action)
    except ControlError as e:
        return False, str(e).partition("|")[2] or str(e)


def parse_local(s, what):
    """'2026-12-24T18:00' (datetime-local, lokal tid paa Pi'en) -> epoch."""
    try:
        return time.mktime(datetime.datetime.strptime(str(s), "%Y-%m-%dT%H:%M").timetuple())
    except ValueError:
        raise ControlError("400|Ugyldigt %s." % what)


def _set_last(st, label, ok, sent=True):
    """sent=False: noget er kun gemt (planlagt/annulleret), der er ikke sendt en kommando til anlaegget."""
    st["last"] = {"label": label, "ts": int(time.time()), "ok": ok, "sent": sent}


def _lower_dhw(cfg):
    """Saenker varmt vand og noterer resultatet i tilstanden. Returnerer (ok, output)."""
    ok, out = _try_action(cfg, "holiday_dhw_on")
    with _state_lock:
        st = load_state(cfg)
        if st.get("holiday"):
            st["holiday"]["dhw_ok"] = bool(ok)
            if not ok:
                st["holiday"]["retry"] = time.time() + cfg["retry_s"]
            save_state(cfg, st)
    return ok, out


def finish_holiday(cfg, label):
    """Afslutter ferietilstand: '-b auto', derefter varmt vand tilbage til normal. Returnerer (ok, output, advarsel).
    ok=False: varmen blev IKKE sat tilbage (intet er aendret). Er kun varmt vand tilbage, markeres 'ending' og proeves igen.
    Efter en afslutning huskes tidspunktet i 'after', saa siden kan kontrollere, at FW120 faktisk gik tilbage paa Auto,
    og saa 'Send afslutning igen' kan sende baade varme og varmt vand en gang til, hvis kommandoen ikke naaede frem."""
    with _state_lock:
        st0 = load_state(cfg)
    h, after = st0.get("holiday"), st0.get("after")
    want_dhw = bool(h.get("dhw")) if h else bool(after and after.get("dhw"))
    out, warn = "", None
    if not (h and h.get("ending")):
        ok, out = _try_action(cfg, "holiday_off")
        if not ok:
            with _state_lock:
                st = load_state(cfg)
                _set_last(st, label + " - FEJL", False)
                if st.get("holiday"):
                    st["holiday"]["retry"] = time.time() + cfg["retry_s"]
                save_state(cfg, st)
            return False, out, None
    if want_dhw:
        ok2, out2 = _try_action(cfg, "holiday_dhw_off")
        out = (out + "\n" + out2).strip()
        if not ok2:
            with _state_lock:
                st = load_state(cfg)
                if st.get("holiday"):
                    st["holiday"]["ending"] = True
                    st["holiday"]["retry"] = time.time() + cfg["retry_s"]
                else:
                    st["after"] = {"ts": int(time.time()), "dhw": True}
                _set_last(st, label + " - varmt vand ikke sat tilbage", False)
                save_state(cfg, st)
            n = dhw_info(cfg)["normal"]
            warn = "Varmen er sat tilbage på automatik, men varmt vand kunne IKKE sættes tilbage til %s. Dashboardet prøver igen automatisk." % (
                "%s °C" % n if n else "den normale temperatur")
            return True, out, warn
    with _state_lock:
        st = load_state(cfg)
        st["holiday"] = None
        st["after"] = {"ts": int(time.time()), "dhw": want_dhw}
        _set_last(st, label, True)
        save_state(cfg, st)
    return True, out, None


def do_action(cfg, action, start=None, until=None, dhw=False):
    """Returnerer (ok, output, advarsel)."""
    if action not in ACTION_LABELS:
        raise ControlError("400|Ukendt handling.")
    now = time.time()
    if action == "holiday_on":
        if not cfg["actions"].get("holiday_on"):
            raise ControlError("400|holiday_on er ikke sat op i ht_dashboard.json.")
        dhw_req = bool(dhw)
        if dhw_req and not dhw_info(cfg)["available"]:
            raise ControlError("400|Varmt vand er ikke slået til eller sat korrekt op i ht_dashboard.json: %s" % (dhw_info(cfg)["problem"] or "holiday_dhw er false"))
        start_ts = parse_local(start, "starttidspunkt") if start else None
        if start_ts is not None and start_ts <= now + 60:
            start_ts = None                                   # tidspunkt i denne/forrige minut = start nu
        until_ts = parse_local(until, "sluttidspunkt") if until else None
        base = start_ts or now
        if until_ts is not None and until_ts <= base + 60:
            raise ControlError("400|Sluttidspunktet skal ligge efter starten.")
        for t, nm in ((start_ts, "Starten"), (until_ts, "Slutningen")):
            if t is not None and t > now + 90 * 86400:
                raise ControlError("400|%s kan højst planlægges 90 dage frem." % nm)
        if start_ts is None:                                  # START NU
            ok, out = run_action(cfg, "holiday_on")
            with _state_lock:
                st = load_state(cfg)
                _set_last(st, "Ferietilstand startet", ok)
                if ok:
                    st["holiday"] = {"status": "active", "start": int(now), "until": until_ts, "temp": cfg["holiday_temp"],
                                     "retry": 0, "dhw": dhw_req, "dhw_ok": False}
                    st["after"] = None
                save_state(cfg, st)
            warn = None
            if ok and dhw_req:
                ok2, out2 = _lower_dhw(cfg)
                out = (out + "\n" + out2).strip()
                if not ok2:
                    warn = "Varmen er på frostsikring, men varmt vand kunne IKKE sænkes. Dashboardet prøver igen automatisk."
            return ok, out, warn
        with _state_lock:                                     # PLANLAEG
            st = load_state(cfg)
            st["holiday"] = {"status": "planned", "start": start_ts, "until": until_ts, "temp": cfg["holiday_temp"],
                             "retry": 0, "dhw": dhw_req, "dhw_ok": False}
            st["after"] = None
            _set_last(st, "Ferietilstand planlagt", True, sent=False)
            save_state(cfg, st)
        ctl_log(cfg, "Ferietilstand planlagt: start %s, slut %s, varmt vand %s" % (
            time.strftime("%Y-%m-%d %H:%M", time.localtime(start_ts)),
            time.strftime("%Y-%m-%d %H:%M", time.localtime(until_ts)) if until_ts else "ingen", "ja" if dhw_req else "nej"))
        return True, "Planlagt - der sendes ingen kommando før starttidspunktet.", None
    # holiday_off
    with _state_lock:
        h = load_state(cfg).get("holiday")
    if h and h.get("status") == "planned":                    # kun en plan: slet den, send intet til anlaegget
        with _state_lock:
            st = load_state(cfg)
            st["holiday"] = None
            _set_last(st, "Planlagt ferietilstand annulleret", True, sent=False)
            save_state(cfg, st)
        ctl_log(cfg, "Planlagt ferietilstand annulleret")
        return True, "Den planlagte ferietilstand er annulleret (intet sendt til anlægget).", None
    return finish_holiday(cfg, "Ferietilstand afsluttet")


def scheduler(cfg, stop):
    """Starter en planlagt ferietilstand, afslutter den ved sluttidspunktet og proever igen, hvis noget fejlede
    (overlever genstart)."""
    while not stop.wait(cfg["scheduler_s"]):
        try:
            with _state_lock:
                h = load_state(cfg).get("holiday")
            now = time.time()
            if not h or now < h.get("retry", 0):
                continue
            status = h.get("status", "active")
            if status == "planned":
                if h.get("until") and now >= h["until"]:
                    ctl_log(cfg, "Planlagt ferietilstand er udløbet uden at være startet - ryddet")
                    with _state_lock:
                        st = load_state(cfg)
                        st["holiday"] = None
                        _set_last(st, "Planlagt ferietilstand udløb uden start", False, sent=False)
                        save_state(cfg, st)
                elif now >= h["start"]:
                    ctl_log(cfg, "Starttidspunkt nået - sender holiday_on")
                    ok, _ = _try_action(cfg, "holiday_on")
                    with _state_lock:
                        st = load_state(cfg)
                        _set_last(st, "Ferietilstand startet (planlagt)", ok)
                        if st.get("holiday"):
                            if ok:
                                st["holiday"]["status"] = "active"
                                st["holiday"]["start"] = int(time.time())
                                st["after"] = None
                            else:
                                st["holiday"]["retry"] = time.time() + cfg["retry_s"]      # proev igen
                        save_state(cfg, st)
                    if ok and h.get("dhw"):
                        _lower_dhw(cfg)
            elif h.get("ending"):                                 # varmen er tilbage, varmt vand mangler endnu
                ctl_log(cfg, "Prøver igen: sætter varmt vand tilbage")
                finish_holiday(cfg, "Ferietilstand afsluttet (automatisk)")
            elif h.get("until") and now >= h["until"]:
                ctl_log(cfg, "Sluttidspunkt nået - afslutter ferietilstand")
                finish_holiday(cfg, "Ferietilstand afsluttet (automatisk)")
            elif h.get("dhw") and not h.get("dhw_ok"):            # varmen er paa frost, men varmt vand blev ikke saenket
                ctl_log(cfg, "Prøver igen: sænker varmt vand")
                _lower_dhw(cfg)
        except Exception as e:                                          # noqa
            ctl_log(cfg, "scheduler: %s" % e)
            try:
                with _state_lock:
                    st = load_state(cfg)
                    if st.get("holiday"):
                        st["holiday"]["retry"] = time.time() + cfg["retry_s"]
                        save_state(cfg, st)
            except Exception:
                pass


def api_control_status(cfg):
    with _state_lock:
        st = load_state(cfg)
    h = st.get("holiday")
    if h and "status" not in h:
        h["status"] = "active"                                          # gammel state-fil
    after = st.get("after")
    if after and (h or time.time() - after.get("ts", 0) > 7200):        # kun efter en afslutning, og ikke for evigt
        after = None
    return {"enabled": control_enabled(cfg), "configured": bool(cfg["actions"].get("holiday_on")),
            "holiday_temp": cfg["holiday_temp"], "holiday": h, "after": after, "last": st.get("last"), "now": time.time(),
            "dhw": dhw_info(cfg)}


# ---------------------------------------------------------------- API
def midnight():
    d = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return int(time.mktime(d.timetuple()))


def api_now(cfg):
    n = read_now(cfg)
    out = {"ts": n["ts"], "age": n["age"], "stale": n["age"] > cfg["stale_s"], "stale_s": cfg["stale_s"],
           "err": n.get("err"), "heater": n["heater"], "dhw": n["dhw"], "dhw_age": n["dhw_age"], "counters_today": {}}
    try:
        db = sqlite3.connect(cfg["db"], timeout=30)
        for col, fld in HIST:
            if col.startswith("c_"):
                r = db.execute("SELECT %s FROM samples WHERE ts>=? AND %s IS NOT NULL ORDER BY ts LIMIT 1" % (col, col), (midnight(),)).fetchone()
                cur = n["heater"].get(fld)
                if r and cur is not None and cur >= r[0]:
                    out["counters_today"][fld] = cur - r[0]
        db.close()
    except Exception:
        pass
    return out


RANGES = {"6h": (6 * 3600, 60), "24h": (24 * 3600, 300), "7d": (7 * 86400, 1800)}


def api_history(cfg, rng):
    span, b = RANGES.get(rng, RANGES["24h"])
    db = sqlite3.connect(cfg["db"], timeout=30)
    sel = ",".join("AVG(%s)" % c for c in COLS)
    rows = db.execute("SELECT (ts/?)*? t, %s FROM samples WHERE ts>=? GROUP BY t ORDER BY t" % sel, (b, b, int(time.time()) - span)).fetchall()
    db.close()
    return {"cols": ["ts"] + COLS, "rows": [list(r) for r in rows], "span": span}


def cmd_discover(cfg):
    p = os.path.join(cfg["rrd_dir"], cfg["rrd_heater"])
    try:
        n = read_now(cfg, 0)
    except Exception as e:
        print("Fejl: %s" % e)
        if "lock" in str(e).lower():
            print("-> Filen er låst, mens HT3 skriver til den. Efter en (gen)installation kan det tage lang tid på en Pi 1 - vent og prøv igen.\n"
                  "   Genstart ikke, kør ikke create_databases.py igen, og slet ingen filer i databasemappen.")
        else:
            print("-> tjek 'rrdtool' ('sudo apt-get install rrdtool') og rrd_dir i ht_dashboard.json")
        return 1
    print("Kilde: %s\nSeneste opdatering: %s (%s siden)" % (p, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(n["ts"])), fmt_age(n["age"])))
    if n["age"] > cfg["stale_s"]:
        print("ADVARSEL: data er ikke friske (mere end %d sek. gamle). Tjek ht_proxy/ht_collgate og Pi'ens ur (timedatectl).\n"
              "          Lige efter en (gen)installation eller en genstart kan det tage lang tid, før HT3 har indhentet tiden.\n"
              "          Stoppede data kort efter, at du sendte en kommando med ht_netclient, så se README: 'ht_proxy går ned, når ht_netclient tilslutter'." % cfg["stale_s"])
    print("\nheizgeraet:")
    for k, v in n["heater"].items():
        print("  %-20s %r" % (k, v))
    print("\nwarmwasser (%s)%s:" % (cfg["rrd_dhw"], "  - %s siden" % fmt_age(n["dhw_age"]) if n.get("dhw_age") is not None else ""))
    for k, v in n["dhw"].items():
        print("  %-20s %r" % (k, v))
    print("\nVarmt vand-temperatur tolket som: %r" % dhw_temp(n["dhw"]))
    try:
        hc = read_hc(cfg, 1, 0)
        print("\nFW120 heizkreis 1 - %s siden (rumtemperatur T_ist_HK = %r):" % (fmt_age(hc["age"]), hc["vals"].get("T_ist_HK")))
        for k, v in hc["vals"].items():
            print("  %-20s %r" % (k, v))
    except Exception as e:
        print("\nFW120 heizkreis 1: %s" % e)
    print("\nFerietilstand: %s" % ("AKTIV (control_pin er sat)" if control_enabled(cfg) else "slået fra (sæt control_pin i ht_dashboard.json)"))
    print("ht_netclient: %s (%s)" % (cfg["netclient"], "findes" if os.path.exists(cfg["netclient"]) else "FINDES IKKE"))
    for k in ("holiday_on", "holiday_off"):
        print("  %-16s %s" % (k, cfg["actions"].get(k) or "- ikke sat op -"))
    d = dhw_info(cfg)
    if d["available"]:
        print("Varmt vand i ferietilstand: JA - sænkes til %d °C og sættes tilbage til %d °C (ht_netclient -dhw_temp; IKKE afprøvet - test i terminalen først)" % (d["holiday"], d["normal"]))
    else:
        print("Varmt vand i ferietilstand: NEJ (%s)" % (d["problem"] or "holiday_dhw er false"))
    return 0


# ---------------------------------------------------------------- web
HTML = r"""<!doctype html><html lang="da"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Heatronic – temperaturer, drift og ferietilstand</title>
<style>
:root{--bg:#f4f6f9;--card:#fff;--fg:#17212b;--mut:#66768a;--line:#e3e8ef;--ok:#2f9e44;--warn:#e8590c;--off:#aab4c0;--bad:#e03131;
--c1:#e03131;--c2:#f08c00;--c3:#1c7ed6;--c4:#2f9e44;--c5:#9c36b5;--c6:#2b2f36;--bar:#1c7ed6;--acc:#1c7ed6;--a:#8895a7;
--sh:0 1px 2px rgba(16,24,40,.05),0 1px 3px rgba(16,24,40,.04)}
@media(prefers-color-scheme:dark){:root{--c6:#dee2e6;--bg:#0f141a;--card:#18202a;--fg:#e8eef4;--mut:#93a3b5;--line:#2a3643;--off:#556270;--bad:#ff6b6b;--sh:none}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,"Segoe UI",Roboto,sans-serif;-webkit-text-size-adjust:100%}
main{max-width:1040px;margin:0 auto;padding:20px 16px 44px}
svg{display:block}
/* header */
header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px}
.brand{display:flex;align-items:center;gap:12px}
.logo{width:40px;height:40px;border-radius:12px;background:linear-gradient(135deg,#f08c00,#e8590c);color:#fff;display:flex;align-items:center;justify-content:center;box-shadow:var(--sh)}
h1{font-size:21px;line-height:1.1;margin:0;font-weight:700;letter-spacing:-.01em}
.tag{font-size:12px;color:var(--mut);margin-top:2px}
#upd{display:inline-flex;flex-wrap:wrap;align-items:center;gap:2px 8px;max-width:100%;padding:6px 13px;border:1px solid var(--line);border-radius:999px;background:var(--card);font-size:13px;color:var(--mut);box-shadow:var(--sh)}
#upd span{white-space:nowrap}
#upd .live{width:8px;height:8px;border-radius:50%;background:var(--ok);box-shadow:0 0 0 3px rgba(47,158,68,.2);flex:none}
#upd .live.old{background:var(--warn);box-shadow:0 0 0 3px rgba(232,89,12,.22)}
.banner{background:#fff3bf;color:#5c4400;border:1px solid #f1c40f;border-radius:12px;padding:11px 14px;margin:0 0 14px;display:none;font-size:14px;line-height:1.5}
.banner b{display:block;margin-bottom:3px}
/* faner */
.mtabs{display:flex;gap:4px;border-bottom:1px solid var(--line)}
.mtabs button{border:0;border-bottom:3px solid transparent;background:transparent;color:var(--mut);padding:10px 16px;font:inherit;font-weight:600;cursor:pointer;margin-bottom:-1px;border-radius:8px 8px 0 0}
.mtabs button.on{color:var(--fg);border-bottom-color:var(--acc)}.mtabs button:hover{color:var(--fg)}
/* sektioner */
.sec{margin-top:26px}.sec>*+*{margin-top:12px}.sec>.sec-h{margin-top:0}
.sec-h{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px}
h2{font-size:12.5px;text-transform:uppercase;letter-spacing:.09em;color:var(--mut);margin:0;font-weight:700}
.sec-n{font-size:12px;color:var(--mut)}
.grid{display:grid;gap:12px}
.tg{grid-template-columns:repeat(auto-fit,minmax(215px,1fr))}
.gg{grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}
.two{grid-template-columns:repeat(auto-fit,minmax(320px,1fr))}
.statrow{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}
/* kort */
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;box-shadow:var(--sh);min-width:0}
.card-h{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.card-t{font-weight:650;font-size:14px}
.lbl{color:var(--mut);font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.06em}
.val{font-size:30px;font-weight:700;line-height:1.1;margin-top:4px;letter-spacing:-.01em;font-variant-numeric:tabular-nums}
.val small{font-size:14px;font-weight:600;color:var(--mut);letter-spacing:0}
.sub{color:var(--mut);font-size:12px;margin-top:2px}
/* ikon-badge */
.ib{width:32px;height:32px;border-radius:10px;display:inline-flex;align-items:center;justify-content:center;flex:none;color:var(--a);background:rgba(127,127,127,.14);background:color-mix(in srgb,var(--a) 15%,transparent)}
.ib.lg{width:46px;height:46px;border-radius:13px}.ib.lg svg{width:24px;height:24px}
/* temperatur-fliser */
.tt{display:flex;flex-direction:column;position:relative;overflow:hidden;padding-left:18px}
.tt::before{content:"";position:absolute;left:0;top:0;bottom:0;width:5px;background:var(--a)}
.tt-top{display:flex;justify-content:space-between;align-items:center;gap:8px}
.tt .lbl{min-width:0;hyphens:manual;overflow-wrap:break-word;line-height:1.25;font-size:11px;letter-spacing:.04em}
.pills{display:flex;gap:6px;flex-wrap:wrap;margin-top:auto;padding-top:10px}
.pill{font-size:12px;font-weight:600;padding:3px 10px;border-radius:999px;border:1px solid var(--a);background:rgba(127,127,127,.10);background:color-mix(in srgb,var(--a) 13%,transparent);white-space:nowrap}
/* forældede data (filen er ikke opdateret for nylig) */
.old .val,.old .pill,.old .ib,.old .st-v,.old .lbl,.old .sub{opacity:.45}
.old.tt::before{opacity:.3}
.oldtag{display:inline-block;font-size:11.5px;font-weight:700;line-height:1.25;color:#c2410c;background:rgba(232,89,12,.12);border:1px solid rgba(232,89,12,.45);border-radius:12px;padding:3px 9px;max-width:100%}
@media(prefers-color-scheme:dark){.oldtag{color:#ffa94d}}
/* status */
.stat{display:flex;align-items:center;gap:14px;padding:14px 16px}
.stat.stt{background:var(--card);background:color-mix(in srgb,var(--a) 8%,var(--card));border-color:var(--line);border-color:color-mix(in srgb,var(--a) 38%,var(--line))}
.st-b{min-width:0;flex:1}.st-top{display:flex;justify-content:space-between;align-items:center;gap:8px}
.st-v{font-size:22px;font-weight:700;line-height:1.15;margin-top:2px}
.code{font-size:11px;color:var(--mut);border:1px solid var(--line);border-radius:6px;padding:0 6px;white-space:nowrap}
.st-auto{--a:#2f9e44}.st-man{--a:#e8590c}.lv-day{--a:#f59f00}.lv-night{--a:#5c6bc0}.lv-frost{--a:#15aabf}.st-unk{--a:#8895a7}.st-flame{--a:#e8590c}.st-poff{--a:#8895a7}
/* drift */
.chips{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:0 28px;padding:6px 16px}
.it{display:flex;align-items:center;gap:10px;padding:10px 2px;font-size:14px;font-weight:600;border-bottom:1px solid var(--line)}
.it-s{margin-left:auto;font-size:12px;font-weight:500;color:var(--mut)}.it.on .it-s{color:var(--ok);font-weight:700}
.dot{width:12px;height:12px;border-radius:50%;background:var(--off);flex:none}
.dot.on{background:var(--ok);box-shadow:0 0 0 4px rgba(47,158,68,.2)}.dot.flame.on{background:var(--warn);box-shadow:0 0 0 4px rgba(232,89,12,.22)}
.bar{height:10px;border-radius:6px;background:var(--line);overflow:hidden;margin-top:10px}.bar i{display:block;height:100%;background:var(--bar);width:0;transition:width .4s;border-radius:6px}
/* graf */
.tabs{display:inline-flex;border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--card)}
.tabs button{border:0;background:transparent;color:var(--mut);padding:6px 13px;font:inherit;font-size:13px;font-weight:600;cursor:pointer}
.tabs button+button{border-left:1px solid var(--line)}.tabs button.on{background:var(--fg);color:var(--bg)}
canvas{width:100%;height:260px;display:block;touch-action:pan-y}
.cw{position:relative}
.vl{position:absolute;top:10px;bottom:24px;width:1px;background:var(--mut);opacity:.6;display:none;pointer-events:none}
.tip{position:absolute;top:8px;z-index:2;display:none;pointer-events:none;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 11px;box-shadow:0 6px 18px rgba(16,24,40,.2);font-size:12px;white-space:nowrap}
.tip b{display:block;margin-bottom:5px;font-size:12px}
.tip div{display:flex;align-items:center;gap:8px;padding:2px 0}.tip i{width:9px;height:9px;border-radius:50%;flex:none}
.tip .v{margin-left:auto;padding-left:14px;font-weight:700;font-variant-numeric:tabular-nums}
.legend{display:flex;gap:8px 18px;flex-wrap:wrap;font-size:12.5px;color:var(--fg);margin-top:10px}
.legend i{display:inline-block;width:18px;height:3px;margin-right:6px;vertical-align:middle;border-radius:2px}
.legend i.dash{background:none!important;border-top:3px dashed var(--lc);height:0;width:20px}
table{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:8px 4px;border-bottom:1px solid var(--line);text-align:left}tr:last-child td{border-bottom:0}
th{color:var(--mut);font-size:11.5px;text-transform:uppercase;letter-spacing:.05em}td.r,th.r{text-align:right}
/* ferietilstand */
.badge{font-size:12px;font-weight:700;padding:4px 12px;border-radius:999px;border:1px solid var(--line);color:var(--mut);background:rgba(127,127,127,.10)}
.badge.b-act{color:#c2410c;border-color:#f08c00;background:rgba(240,140,0,.14)}.badge.b-plan{color:var(--acc);border-color:var(--acc);background:rgba(28,126,214,.12)}
.vh{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.vh-t{flex:1 1 280px;min-width:0}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--card)}
.seg button{border:0;background:transparent;color:var(--fg);padding:9px 18px;font:inherit;font-weight:600;cursor:pointer}
.seg button+button{border-left:1px solid var(--line)}.seg button.on{background:var(--acc);color:#fff}
.hol{--a:#e8590c;margin-top:16px;border:1px solid rgba(232,89,12,.45);background:rgba(232,89,12,.07);border-radius:12px;padding:14px 16px}
.hol.plan{--a:#1c7ed6;border-color:rgba(28,126,214,.45);background:rgba(28,126,214,.07)}
.hol-h{display:flex;align-items:center;gap:9px;font-weight:700;font-size:14px}
.hol-h i{width:9px;height:9px;border-radius:50%;background:var(--a);box-shadow:0 0 0 4px rgba(232,89,12,.2);flex:none}
.hol.plan .hol-h i{box-shadow:0 0 0 4px rgba(28,126,214,.2)}
.tl{display:flex;align-items:center;gap:16px;margin-top:12px}
.tl-p{min-width:0}.tl-d{font-weight:650;font-size:14px;margin-top:3px}
.tl-t{font-size:24px;font-weight:700;line-height:1.1;font-variant-numeric:tabular-nums}.tl-t.sm{font-size:13px;font-weight:600;color:var(--mut)}
.tl-l{flex:1;min-width:28px;height:2px;border-radius:2px;background:var(--a);opacity:.5;position:relative}
.tl-l::after{content:"";position:absolute;right:0;top:-4px;width:8px;height:8px;border-top:2px solid var(--a);border-right:2px solid var(--a);transform:rotate(45deg)}
.chk{margin-top:12px;padding-top:10px;border-top:1px dashed rgba(127,127,127,.35);font-size:13px}
.chk+.chk{border-top:0;margin-top:6px;padding-top:0}
.chk span{display:inline-block;width:18px;font-weight:700}.chk.ok span{color:var(--ok)}.chk.wait span{color:var(--warn)}.chk.warn span{color:var(--bad)}
.alertbox{margin-top:16px;border:1px solid rgba(224,49,49,.55);background:rgba(224,49,49,.08);border-radius:12px;padding:12px 14px;font-size:13.5px;line-height:1.5}
.alertbox b{display:block;margin-bottom:2px}
.aft{margin-top:16px;border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:rgba(127,127,127,.05)}
.aft.bad{border-color:rgba(224,49,49,.55);background:rgba(224,49,49,.06)}
.panel{margin-top:16px;padding:16px;border:1px solid var(--line);border-radius:12px;background:rgba(127,127,127,.05)}
.form{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;align-items:start}
.fld label{display:block;font-size:12.5px;font-weight:650;margin-bottom:5px}.fld .opt{font-weight:400;color:var(--mut)}
.fld input{width:100%;height:42px;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:10px;padding:0 12px;font:inherit}
.fld input:focus{outline:2px solid var(--acc);outline-offset:1px;border-color:transparent}
.fld.wide{grid-column:1/-1}
.fld label.ck{display:flex;align-items:center;gap:10px;cursor:pointer;font-size:14px;font-weight:650;margin:0}
.fld .ck input{width:20px;height:20px;padding:0;border-radius:5px;accent-color:var(--acc);flex:none}
.hint{font-size:11.5px;color:var(--mut);margin-top:5px}
.fld.wide .hint{margin-left:30px}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:16px}
.btn{height:42px;border:1px solid var(--acc);background:var(--acc);color:#fff;border-radius:10px;padding:0 18px;font:inherit;font-weight:650;cursor:pointer}
.btn:hover{filter:brightness(1.07)}.btn.ghost{background:transparent;color:var(--acc)}.btn:disabled{opacity:.5;cursor:not-allowed}
.foot{border-top:1px solid var(--line);margin-top:16px;padding-top:12px}
.msg{margin-top:14px;font-size:13px;white-space:pre-wrap;word-break:break-word;border-radius:10px;padding:9px 12px;background:rgba(127,127,127,.10)}.msg:empty{display:none}
.msg.ok{color:var(--ok);background:rgba(47,158,68,.10);border:1px solid rgba(47,158,68,.3)}
.msg.note{color:var(--fg);background:rgba(240,140,0,.10);border:1px solid rgba(240,140,0,.45)}
.msg.err{color:#e03131;font-weight:600;background:rgba(224,49,49,.08);border:1px solid rgba(224,49,49,.3)}
details summary{cursor:pointer;color:var(--mut);font-size:13px;margin-top:8px}details p{margin:6px 0 0}
pre{background:rgba(127,127,127,.12);padding:10px;border-radius:10px;overflow:auto;font-size:12px;max-height:260px}
@media(max-width:600px){
 main{padding:14px 12px 36px}.tg{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.tt .ib{width:26px;height:26px;border-radius:8px}.tt .ib svg{width:15px;height:15px}.tt .lbl{font-size:10.5px;letter-spacing:.04em;min-width:0}.tt-top{gap:6px}.statrow{grid-template-columns:1fr;gap:10px}
 .oldtag{font-size:10.5px;padding:2px 7px}.val{font-size:25px}.card{padding:12px 13px}.tt{padding-left:17px}.pill{font-size:11.5px;padding:2px 8px}
 .seg{width:100%}.seg button{flex:1}.btn{flex:1 1 100%}.tl{gap:10px}.tl-t{font-size:20px}.hol{padding:12px 13px}.panel{padding:13px}canvas{height:230px}.sec{margin-top:22px}
}
</style></head><body><main>
<header>
 <div class="brand"><span class="logo"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3c1 4 5 5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-9z"/></svg></span><div><h1>Heatronic</h1><div class="tag">FW120 · hometop HT3</div></div></div>
 <div id="upd">Henter data…</div>
</header>
<div class="banner" id="stale"></div>

<div class="mtabs" role="tablist" aria-label="Visning">
 <button type="button" role="tab" id="mt-over" class="on" aria-selected="true">Oversigt</button>
 <button type="button" role="tab" id="mt-graf" aria-selected="false">Graf og drift</button>
</div>

<div id="tab-over">
 <section class="sec">
  <div class="sec-h"><h2>Temperaturer</h2><span class="sec-n" id="hcnote"></span></div>
  <div class="grid tg" id="temps"></div>
  <div class="statrow" id="fwst"></div>
 </section>
 <section class="sec">
  <div class="sec-h"><h2 id="hh">Ferietilstand (15 °C)</h2><span id="hbadge"></span></div>
  <div class="card ctl" id="ctl">Henter…</div>
 </section>
</div>

<div id="tab-graf" hidden>
 <section class="sec">
  <div class="sec-h"><h2>Temperaturer – historik</h2></div>
  <div class="card"><div class="card-h"><div class="card-t">Temperaturforløb <span class="sec-n">(°C)</span></div><div class="tabs" id="tabs"></div></div><div class="cw"><canvas id="c_t"></canvas><div class="vl"></div><div class="tip"></div></div><div class="legend" id="lg_t"></div></div>
 </section>
 <section class="sec">
  <div class="sec-h"><h2>Drift og status</h2></div>
  <div class="card chips" id="chips"></div>
  <div class="grid gg" id="gauges"></div>
  <div class="card"><div class="card-h"><div class="card-t">Modulation og brænder</div><span class="sec-n">historik</span></div><div class="cw"><canvas id="c_p"></canvas><div class="vl"></div><div class="tip"></div></div><div class="legend" id="lg_p"></div></div>
  <div class="grid two">
   <div class="card"><div class="card-h"><div class="card-t">Tællere fra fyret</div></div><table id="cnt"></table></div>
   <div class="card"><div class="card-h"><div class="card-t">Koder og tilstand</div></div><table id="codes"></table></div>
  </div>
 </section>
</div>

</main><script>
const $=s=>document.querySelector(s);
const f=(n,d=1)=>n==null?"\u2013":Number(n).toLocaleString("da-DK",{minimumFractionDigits:d,maximumFractionDigits:d});
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
async function j(u){const r=await fetch(u);if(!r.ok){let m=u+" "+r.status;try{const b=await r.json();if(b&&b.error)m=b.error}catch(e){}throw new Error(m)}return r.json()}
const on=v=>v!=null&&v>0;
const has=v=>v!=null&&v!==0;          // en temperatur der er sat og ikke 0
let rng="24h",H=null,SS=300;           // SS = efter så mange sekunder regnes data for forældede
/* alder i sekunder -> "12 sek.", "5 min.", "3 t. 20 min.", "1256 dage 4 t." */
function fmtAge(s){s=Math.max(0,Math.round(s));if(s<90)return s+" sek.";if(s<7200)return Math.round(s/60)+" min.";
 if(s<172800)return Math.floor(s/3600)+" t. "+Math.floor(s%3600/60)+" min.";return Math.floor(s/86400)+" dage "+Math.floor(s%86400/3600)+" t."}
const isOld=a=>a!=null&&a>SS;
const oldTag=a=>isOld(a)?`<span class="oldtag">forældet \u00b7 ${fmtAge(a)}</span>`:"";
const IC={
 room:'<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/>',
 flame:'<path d="M12 3c1 4 5 5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-9z"/>',
 therm:'<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/>',
 drop:'<path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z"/>',
 sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
 moon:'<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
 snow:'<path d="M12 2v20M4.2 7l15.6 10M19.8 7L4.2 17"/><path d="M9 4l3 2 3-2M9 20l3-2 3 2"/>',
 auto:'<path d="M21 12a9 9 0 0 1-15.5 6.2M3 12A9 9 0 0 1 18.5 5.8"/><path d="M18 2v4h-4M6 22v-4h4"/>',
 hand:'<path d="M4 6h8M16 6h4M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="14" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
 diff:'<path d="M7 17V7M7 7l-3 3M7 7l3 3M17 7v10M17 17l-3-3M17 17l3-3"/>',
 case:'<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18"/>'};
const svg=(k,sz)=>`<svg viewBox="0 0 24 24" width="${sz||18}" height="${sz||18}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IC[k]||IC.therm}</svg>`;
function tile(l,v,u,sub){return `<div class="card"><div class="lbl">${l}</div><div class="val">${v}${v!=="\u2013"&&u?` <small>${u}</small>`:""}</div>${sub?`<div class="sub">${sub}</div>`:""}</div>`}
function item(l,v,cls){return `<div class="it ${on(v)?"on":""}"><span class="dot ${cls||""} ${on(v)?"on":""}"></span><span>${l}</span><span class="it-s">${on(v)?"Aktiv":"Fra"}</span></div>`}
/* varmtvands-felter der ikke vises: lagertemperatur (dublet af Ist) og max-grænse */
const DHW_HIDE=k=>/speicher|setpoint_max/i.test(k);
function showBanner(html){const b=$("#stale");if(html){b.innerHTML=html;b.style.display="block"}else b.style.display="none"}
function render(n){
 const h=n.heater;SS=n.stale_s||SS;
 const dt=new Date(n.ts*1000),when=n.age>43200?dt.toLocaleString("da-DK",{day:"numeric",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit"}):dt.toLocaleTimeString("da-DK");
 $("#upd").innerHTML=`<span class="live${n.stale?" old":""}"></span><span>Opdateret ${when}</span><span style="opacity:.75">\u00b7 ${fmtAge(n.age)} siden</span>`;
 let bn="";
 if(n.stale)bn+=`<b>Data er ikke friske \u2013 sidste opdatering for ${fmtAge(n.age)} siden</b>Tjek at ht_proxy og ht_collgate kører. Er HT3 lige (gen)installeret, eller er Pi'en lige startet, kan det tage lang tid, før der kommer nye data (hos mig ca. en halv time på en Pi 1). Vent, og genstart ikke imens. Stoppede data kort efter, at du sendte en kommando med ht_netclient, så se README: <i>ht_proxy går ned, når ht_netclient tilslutter</i>.`
  +(n.age>86400?" Er tallet meget stort, så tjek også Pi'ens ur (<code>timedatectl</code>).":"");
 if(n.err)bn+=(bn?"<br><br>":"")+`<b>Filen kan ikke læses lige nu</b>Den er sandsynligvis låst, mens HT3 skriver til den. Siden viser de seneste kendte værdier og prøver igen automatisk.`;
 showBanner(bn);
 NOW=n;main();renderCtl();
 $("#chips").innerHTML=item("Flamme",h.V_brenner_flamme,"flame")+item("Brændermotor",h.V_brenner_motor)+item("Varmepumpe",h.V_heizungs_pumpe)+item("Ladepumpe (varmt vand)",h.V_speicher_pumpe)+item("Cirkulation",h.V_zirkula_pumpe);
 const pw=Math.max(0,Math.min(100,h.V_leistung||0));
 $("#gauges").innerHTML=`<div class="card"><div class="lbl">Modulation</div><div class="val">${f(h.V_leistung,0)} <small>%</small></div><div class="bar"><i style="width:${pw}%"></i></div></div>`
  +(has(h.V_pressure)?tile("Tryk",f(h.V_pressure,1),"","rå værdi"):"")
  +(has(h.Vch_pump_power)?tile("Pumpeydelse",f(h.Vch_pump_power,0),"%","rå værdi"):"")
  +(h.V_modus!=null?tile("Driftsmode",f(h.V_modus,0),"","kode"):"");
 const N=n.counters_today||{},nm=[["C_betrieb_gesamt","Drift, total"],["C_betrieb_heizung","Drift, rumvarme"],["C_brenner_gesamt","Brænder, total"],["C_brenner_heizung","Brænder, rumvarme"]];
 $("#cnt").innerHTML="<tr><th>Tæller</th><th class='r'>Værdi</th><th class='r'>I dag</th></tr>"+nm.filter(([k])=>h[k]!=null).map(([k,l])=>`<tr><td>${l}</td><td class="r">${f(h[k],0)}</td><td class="r">${N[k]!=null?"+"+f(N[k],0):"\u2013"}</td></tr>`).join("");
 $("#codes").innerHTML=[["Display-kode",h.V_displaycode],["Årsagskode",h.V_causecode]].filter(([,v])=>v!=null).map(([l,v])=>`<tr><td>${l}</td><td class="r">${f(v,0)}</td></tr>`).join("")+`<tr><td colspan="2" class="sub">Kodernes betydning er ikke bekræftet.</td></tr>`;
}
function setup(cv){const d=window.devicePixelRatio||1,w=cv.clientWidth,h=cv.clientHeight;cv.width=w*d;cv.height=h*d;const c=cv.getContext("2d");c.setTransform(d,0,0,d,0,0);c.clearRect(0,0,w,h);return[c,w,h]}
const WD=["søn","man","tirs","ons","tors","fre","lør"];
function tlabel(t,span,full){const d=new Date(t*1000),hm=pad(d.getHours())+":"+pad(d.getMinutes());
 if(full)return WD[d.getDay()]+" "+d.getDate()+"/"+(d.getMonth()+1)+" "+hm;
 return span<=21600?hm:span<=172800?WD[d.getDay()]+" "+hm:WD[d.getDay()]+" "+d.getDate()+"/"+(d.getMonth()+1)}
/* pæne akseværdier: hele trin (1, 2, 5, 10 ...), højst 7 intervaller */
function axisScale(lo,hi){if(hi-lo<4){const m=(hi+lo)/2;lo=m-2;hi=m+2}
 for(const st of [1,2,5,10,20,25,50,100]){const mn=Math.floor(lo/st)*st,mx=Math.ceil(hi/st)*st;if((mx-mn)/st<=7||st===100)return{mn,mx,st}}}
function chart(id,rows,series,opt){const cv=$(id),[c,w,h]=setup(cv),L=42,B=24,T=10,R=10;
 const ix=series.map(s=>H.cols.indexOf(s.k));let vals=[];rows.forEach(r=>ix.forEach(i=>{if(r[i]!=null)vals.push(r[i])}));
 c.font="11px system-ui";c.fillStyle=css("--mut");cv._g=null;
 if(!rows.length||!vals.length){c.textAlign="left";c.fillText("Ingen historik endnu \u2013 der gemmes ét punkt i minuttet",L,40);return}
 let mn,mx,st;if(opt.min!=null){mn=opt.min;mx=opt.max;st=(mx-mn)/4}else{const a=axisScale(Math.min(...vals),Math.max(...vals));mn=a.mn;mx=a.mx;st=a.st}
 const t1=Date.now()/1000,t0=t1-H.span,X=t=>L+(w-L-R)*(t-t0)/(t1-t0),Y=v=>h-B-(h-B-T)*(v-mn)/(mx-mn);
 c.lineWidth=1;c.textAlign="right";
 for(let v=mn;v<=mx+st/1000;v+=st){const y=Math.round(Y(v))+.5;c.strokeStyle=css("--line");c.beginPath();c.moveTo(L,y);c.lineTo(w-R,y);c.stroke();c.fillStyle=css("--mut");c.fillText(f(v,st<1?1:0),L-7,y+4)}
 if(mn<0&&mx>0){const y=Math.round(Y(0))+.5;c.strokeStyle=css("--mut");c.globalAlpha=.55;c.beginPath();c.moveTo(L,y);c.lineTo(w-R,y);c.stroke();c.globalAlpha=1}
 const nt=w<420?2:w<700?3:5;c.fillStyle=css("--mut");
 for(let i=0;i<=nt;i++){c.textAlign=i==0?"left":i==nt?"right":"center";c.fillText(tlabel(t0+(t1-t0)*i/nt,H.span),L+(w-L-R)*i/nt+(i==0?-4:0),h-7)}
 const gap=(H.span>86400*2?3600:900)*(w-L)/(t1-t0);
 series.forEach((s,si)=>{const i=ix[si];c.strokeStyle=css(s.c);c.fillStyle=css(s.c);c.lineJoin="round";c.lineCap="round";c.lineWidth=s.w||2.2;c.setLineDash(s.dash||[]);
  if(s.area){c.globalAlpha=.25;c.beginPath();let a=null,last=null;
   rows.forEach(r=>{const v=r[i];if(v==null)return;const x=X(r[0]);if(a==null){a=x;c.moveTo(x,Y(mn))}c.lineTo(x,Y(v));last=x});
   if(a!=null){c.lineTo(last,Y(mn));c.closePath();c.fill()}c.globalAlpha=1}
  c.beginPath();let pen=false,px=0,lx=null,ly=null;
  rows.forEach(r=>{const v=r[i];if(v==null){pen=false;return}const x=X(r[0]),y=Y(v);if(pen&&x-px>gap)pen=false;pen?c.lineTo(x,y):c.moveTo(x,y);pen=true;px=x;lx=x;ly=y});c.stroke();c.setLineDash([]);
  if(!s.area&&lx!=null){c.beginPath();c.arc(lx,ly,3.6,0,7);c.fillStyle=css(s.c);c.fill();c.lineWidth=1.5;c.strokeStyle=css("--card");c.stroke()}});
 cv._g={rows,w,L,R,X,t0,t1,span:H.span,series,ix,unit:opt.unit||"",gap};hover(cv)}
/* markør: hold musen (eller fingeren) over grafen for at se værdierne på et tidspunkt */
function hover(cv){if(cv._h)return;cv._h=1;const wrap=cv.parentElement,vl=wrap.querySelector(".vl"),tip=wrap.querySelector(".tip");
 const hide=()=>{vl.style.display="none";tip.style.display="none"};
 const move=e=>{const g=cv._g;if(!g)return hide();const p=e.touches?e.touches[0]:e,r=cv.getBoundingClientRect(),x=p.clientX-r.left;
  if(x<g.L||x>g.w-g.R)return hide();
  const t=g.t0+(x-g.L)/(g.w-g.L-g.R)*(g.t1-g.t0);let bi=-1,bd=1e18;g.rows.forEach((row,i)=>{const d=Math.abs(row[0]-t);if(d<bd){bd=d;bi=i}});
  if(bi<0||bd>(g.span>172800?3600:900))return hide();
  const row=g.rows[bi],xp=g.X(row[0]);let h="";
  g.series.forEach((s,si)=>{const v=row[g.ix[si]];if(v==null)return;h+=`<div><i style="background:${css(s.c)}"></i><span>${esc(s.n)}</span><span class="v">${f(v,g.unit==="%"?0:1)} ${g.unit}</span></div>`});
  if(!h)return hide();
  tip.innerHTML=`<b>${tlabel(row[0],g.span,true)}</b>`+h;tip.style.display="block";vl.style.display="block";vl.style.left=xp+"px";
  const tw=tip.offsetWidth;tip.style.left=(xp+16+tw>g.w?Math.max(4,xp-16-tw):xp+16)+"px"};
 cv.addEventListener("mousemove",move);cv.addEventListener("mouseleave",hide);cv.addEventListener("touchstart",move,{passive:true});cv.addEventListener("touchmove",move,{passive:true});cv.addEventListener("touchend",hide)}
/* samme rækkefølge og farver som temperaturfliserne */
const TS=[{k:"t_out",c:"--c4",n:"Udetemperatur"},{k:"room",c:"--c2",n:"Rumtemperatur"},{k:"t_ist",c:"--c1",n:"Fremløb"},{k:"t_soll",c:"--c6",n:"Fremløb sat",dash:[7,5],w:2},{k:"t_ret",c:"--c3",n:"Retur"},{k:"dhw",c:"--c5",n:"Varmt vand"}];
function legend(id,S){$(id).innerHTML=S.map(s=>`<span><i ${s.dash?`class="dash" style="--lc:${css(s.c)}"`:`style="background:${css(s.c)}"`}></i>${s.n}</span>`).join("")}
function charts(){if(!H||$("#tab-graf").hidden)return;
 const used=TS.filter(s=>{const i=H.cols.indexOf(s.k);return H.rows.some(r=>r[i]!=null&&r[i]!==0)||s.k==="t_out"&&H.rows.some(r=>r[i]!=null)});   /* skjul serier uden data */
 chart("#c_t",H.rows,used,{unit:"\u00b0C"});legend("#lg_t",used);
 const rows=H.rows.map(r=>{const x=r.slice();const i=H.cols.indexOf("flame");x[i]=x[i]==null?null:x[i]*100;return x});
 chart("#c_p",rows,[{k:"power",c:"--c2",n:"Modulation %",area:true},{k:"flame",c:"--c1",n:"Brænder aktiv (% af tiden)",w:1.5}],{min:0,max:100,unit:"%"});
 legend("#lg_p",[{c:"--c2",n:"Modulation %"},{c:"--c1",n:"Brænder aktiv (% af tiden)"}])}
function tabs(){$("#tabs").innerHTML="";[["6h","6 timer"],["24h","24 timer"],["7d","7 dage"]].forEach(([k,l])=>{const b=document.createElement("button");b.textContent=l;b.className=k===rng?"on":"";b.onclick=()=>{rng=k;tabs();hist()};$("#tabs").appendChild(b)})}
async function hist(){try{H=await j("api/history?range="+rng);charts()}catch(e){}}
async function live(){try{render(await j("api/now"))}catch(e){
 $("#upd").innerHTML=`<span class="live old"></span><span>Ingen forbindelse til data</span>`;
 showBanner(`<b>Kan ikke læse data lige nu</b>${esc(e.message)}<br>Er HT3 ved at skrive til databasen (fx lige efter en installation), er filen låst, og siden prøver automatisk igen. Tjek ellers at <code>rrdtool</code> er installeret, og at ht_proxy og ht_collgate kører.`)}}

/* ---------------- Temperaturer + FW120 samlet ---------------- */
let NOW=null,HCD=null;
/* Tekster til status og niveau er afprøvet med FW120's drejeknap, ikke fra en officiel beskrivelse. */
const HC_STATUS={1:["Manuel","drejeknap fast på dag, nat eller frost","st-man","hand"],2:["Auto","følger tidsprogram","st-auto","auto"]};
const HC_NIVEAU={1:["Frostsikring","","lv-frost","snow"],2:["Nat","","lv-night","moon"],3:["Dag","","lv-day","sun"]};
/* temperatur-flise: målt værdi stor, sat værdi(er) som farvet pille i samme boks (kun tallet). age = alder på filen; er den for gammel, nedtones boksen */
function ttile(label,v,col,sats,ic,age,unit){const pills=(sats||[]).filter(s=>s&&s[1]!=null&&s[1]!==0).map(s=>`<span class="pill" title="Sat værdi">${s[0]?s[0]+" ":""}${f(s[1])} \u00b0C</span>`).join("");
 return `<div class="card tt${isOld(age)?" old":""}" style="--a:var(${col})"><div class="tt-top"><span class="lbl">${label}</span><span class="ib">${svg(ic)}</span></div><div class="val">${f(v)}${v!=null?` <small>${unit||"\u00b0C"}</small>`:""}</div><div class="pills">${pills}${oldTag(age)}</div></div>`}
function stile(label,v,map,age){const m=map[v]||[f(v,0),"kode \u2013 betydning ikke bekræftet","st-unk","therm"];
 return `<div class="card stat stt ${m[2]}${isOld(age)?" old":""}"><span class="ib lg">${svg(m[3],24)}</span><div class="st-b"><div class="st-top"><span class="lbl">${label}</span><span class="code">kode ${f(v,0)}</span></div><div class="st-v">${m[0]}</div>${m[1]?`<div class="sub">${m[1]}</div>`:""}${isOld(age)?`<div style="margin-top:6px">${oldTag(age)}</div>`:""}</div></div>`}
/* flamme-flise: fyrets flamme (samme værdi som under Drift og status) */
function ftile(label,v,age){const o=on(v);return `<div class="card stat stt ${o?"st-flame":"st-poff"}${isOld(age)?" old":""}"><span class="ib lg">${svg("flame",24)}</span><div class="st-b"><div class="st-top"><span class="lbl">${label}</span></div><div class="st-v">${o?"Aktiv":"Fra"}</div><div class="sub">${o?"flammen er tændt":"flammen er slukket"}</div>${isOld(age)?`<div style="margin-top:6px">${oldTag(age)}</div>`:""}</div></div>`}
function main(){
 if(!NOW)return;
 const h=NOW.heater,d=NOW.dhw||{},ag=NOW.age,C1="--c1",C2="--c2",C3="--c3",C4="--c4",C5="--c5";
 const inUse=c=>c.vals&&Object.entries(c.vals).some(([k,v])=>(/^T_(soll|ist)_HK$/.test(k)||/flow_desired/.test(k))&&v),
  circ=HCD?HCD.circuits:[],used=circ.filter(inUse),multi=used.length>1;
 let t="",st="";
 /* 1. udetemperatur (0,0 \u00b0C er en gyldig udetemperatur) */
 if(h.T_aussen!=null)t+=ttile("Udetemperatur",h.T_aussen,C4,[],"therm",ag);
 /* 2. rumtemperatur fra FW120 */
 used.forEach(c=>{const v=c.vals;if(has(v.T_ist_HK)||has(v.T_soll_HK))t+=ttile("Rumtemperatur"+(multi?" (kreds "+c.n+")":""),has(v.T_ist_HK)?v.T_ist_HK:null,C2,[["",v.T_soll_HK]],"room",c.age)});
 /* 3. fremløb: fyrets sat og FW120's sat (begge vises, med kilde, hvis de er forskellige; forældet FW120-værdi vises ikke) */
 const fw=used.length&&!isOld(used[0].age)?(()=>{const v=used[0].vals,k=Object.keys(v).find(k=>/flow_desired/.test(k));return k?v[k]:null})():null;
 if(h.T_vorlauf_ist!=null){const sats=[];if(h.T_vorlauf_soll!=null)sats.push(["",h.T_vorlauf_soll]);
  if(fw!=null&&fw!==0&&fw!==h.T_vorlauf_soll)sats.push(["",fw]);
  if(sats.length>1){sats[0][0]="fyr";sats[1][0]="FW120"}
  t+=ttile("Fremløbs\u00adtemperatur",h.T_vorlauf_ist,C1,sats,"flame",ag)}
 if(has(h.T_ruecklauf))t+=ttile("Retur",h.T_ruecklauf,C3,[],"therm",ag);
 if(has(h.T_vorlauf_ist)&&has(h.T_ruecklauf))t+=ttile("\u0394T fremløb\u2013retur",h.T_vorlauf_ist-h.T_ruecklauf,C3,[],"diff",ag,"K");
 if(has(h.T_mischer))t+=ttile("Blandeventil",h.T_mischer,C3,[],"therm",ag);
 if(has(h.T_hyd_switch))t+=ttile("Hydr. vekselventil",h.T_hyd_switch,C3,[],"therm",ag);
 /* 4. varmt vand: ist + sat i samme boks; speicher og setpoint_max skjules */
 const dk=Object.keys(d).filter(k=>k.startsWith("T_")&&!DHW_HIDE(k)),ist=dk.find(k=>/ist/i.test(k)),soll=dk.find(k=>/soll/i.test(k)),da=NOW.dhw_age;
 if((ist&&has(d[ist]))||(soll&&has(d[soll])))t+=ttile("Varmt vand",ist&&has(d[ist])?d[ist]:null,C5,[["",soll?d[soll]:null]],"drop",da);
 dk.filter(k=>k!==ist&&k!==soll&&has(d[k])).forEach(k=>{t+=ttile("Varmt vand ("+esc(k.replace(/^T_/,"").toLowerCase())+")",d[k],C5,[],"drop",da)});
 /* FW120 status */
 used.forEach(c=>{const v=c.vals,sfx=multi?" (kreds "+c.n+")":"";
  if(v.V_operation_status!=null)st+=stile("Driftsstatus"+sfx,v.V_operation_status,HC_STATUS,c.age);
  if(v.V_tempera_niveau!=null)st+=stile("Temperaturniveau"+sfx,v.V_tempera_niveau,HC_NIVEAU,c.age);
  const flowK=Object.keys(v).find(k=>/flow_desired/.test(k)),
   known=new Set(["T_soll_HK","T_ist_HK","V_hk_pumpe","V_betriebs_art","V_tempera_niveau","V_operation_status",flowK]);
  Object.entries(v).filter(([k,x])=>!known.has(k)&&!/spare/i.test(k)&&x).forEach(([k,x])=>{t+=tile(esc(k),f(x,1),"","rå værdi")})});
 if(h.V_brenner_flamme!=null)st+=ftile("Flamme",h.V_brenner_flamme,ag);
 $("#temps").innerHTML=t||`<div class="card sub">Ingen temperaturer modtaget endnu.</div>`;
 $("#fwst").innerHTML=st;
 $("#hcnote").textContent=!HCD?"":(!used.length?"Ingen FW120-data modtaget"+(circ[0]&&circ[0].err?" ("+circ[0].err+")":"")+".":"");
}
function renderHC(d){HCD=d;SS=d.stale_s||SS;main();renderCtl()}   /* ferietilstandens kontrollinjer følger de nyeste FW120-data */
async function hcLive(){try{renderHC(await j("api/hc"))}catch(e){$("#hcnote").textContent="Fejl: "+e.message}}

/* ---------------- FERIETILSTAND ---------------- */
let C=null,pin=sessionStorage.getItem("ht_pin")||"",msgTxt="",msgCls="",lastOut="",startVal="",untilVal="",hmode="now",openD={},dhwChk=null;
const pad=n=>String(n).padStart(2,"0"),localIn=d=>d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate())+"T"+pad(d.getHours())+":"+pad(d.getMinutes());
const fmtT=ts=>new Date(ts*1000).toLocaleString("da-DK",{weekday:"short",day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
const fmtIn=v=>new Date(v).toLocaleString("da-DK",{weekday:"short",day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
const fmtD=ts=>{const d=new Date(ts*1000);return{d:d.toLocaleDateString("da-DK",{weekday:"short",day:"numeric",month:"short"}),t:pad(d.getHours())+":"+pad(d.getMinutes())}};
async function post(body){
 const r=await fetch("api/control",{method:"POST",headers:{"Content-Type":"application/json","X-Pin":pin},body:JSON.stringify(body)});
 const t=await r.json().catch(()=>({error:"Ugyldigt svar"}));if(!r.ok)throw new Error(t.error||("Fejl "+r.status));return t}
function showMsg(txt,cls){msgTxt=txt;msgCls=cls;const m=$("#msg");if(m){m.textContent=txt;m.className="msg "+cls}}
/* hvad FW120 selv melder lige nu (varmen) - bruges til at kontrollere, at en kommando faktisk er nået frem. ts = tidspunktet for målingen. */
function fwNow(){if(!HCD)return null;const c=HCD.circuits.find(c=>c.vals&&c.vals.V_tempera_niveau!=null);if(!c)return null;
 const v=c.vals,m=HC_NIVEAU[v.V_tempera_niveau],s=HC_STATUS[v.V_operation_status];
 return{frost:v.V_tempera_niveau===1,auto:v.V_operation_status===2,stale:isOld(c.age),age:c.age,ts:c.ts,statusTxt:s?s[0]:"kode "+v.V_operation_status,lvl:m?m[0]:"niveau "+v.V_tempera_niveau,
  txt:(m?m[0]:"niveau "+v.V_tempera_niveau)+(has(v.T_soll_HK)?" ("+f(v.T_soll_HK)+" \u00b0C)":"")}}
/* varmt vand: status-linje i ferietilstand-boksen. Der kan ikke kontrolleres, om FW120 har modtaget temperaturen (T_soll i warmwasser-filen blandes af HT3 med andre sætpunkter), så der står kun, hvad der er sendt. */
function dhwLine(h,planned,D){const a=D.holiday,b=D.normal;
 if(planned)return `<div class="chk"><span>\u2022</span>Varmt vand sænkes til <b>${a} \u00b0C</b> ved start og sættes tilbage til ${b} \u00b0C ved slut</div>`;
 if(h.ending)return `<div class="chk wait"><span>\u2026</span>Varmen er tilbage på automatik, men <b>varmt vand er endnu ikke sat tilbage til ${b} \u00b0C</b> \u2013 dashboardet prøver igen</div>`;
 if(h.dhw_ok)return `<div class="chk"><span>\u2022</span>Varmt vand: kommandoen om <b>${a} \u00b0C</b> er sendt \u2013 kan ikke bekræftes herfra, så kontrollér på FW120's display. Sættes tilbage til ${b} \u00b0C ved slut</div>`;
 return `<div class="chk wait"><span>\u2026</span>Varmt vand er endnu ikke sænket til ${a} \u00b0C \u2013 dashboardet prøver igen</div>`}
/* efter en afslutning: kontrollér, at FW120 faktisk er tilbage på Auto. ht_netclient afslutter uden fejl, selv om intet nåede frem. */
function afterCard(A,D){
 const fw=fwNow(),el=Math.max(0,Date.now()/1000-A.ts),at=fmtD(A.ts).t;
 let cls,ic,txt,again=false,nc=false;
 if(!fw){cls="wait";ic="\u2026";txt="FW120-data mangler \u2013 kan ikke bekræfte afslutningen";again=el>180}
 else if(fw.stale){cls="warn";ic="!";txt=`FW120-data er forældede (${fmtAge(fw.age)}) \u2013 kan ikke bekræfte, at varmen er tilbage på Auto`;again=true}
 else if(fw.ts<A.ts){if(el<180){cls="wait";ic="\u2026";txt="Venter på, at FW120 melder tilbage efter afslutningen\u2026"}else{cls="warn";ic="!";txt=`Intet nyt fra FW120 ${fmtAge(el)} efter afslutningen \u2013 seneste måling er fra før kommandoen`;again=true}}
 else if(fw.auto){if(el>7200)return "";cls="wait";ic="?";txt=`FW120 melder <b>Auto</b> (kl. ${fmtD(fw.ts).t}). <b>Kig på FW120's display:</b> står der <b>NC</b> eller \u201dNETCOM AKTIV\u201d, er regulatoren stadig i NetCom-mode og følger ikke sit eget program. Svar <b>Ja</b> til \u201dAfbryd driftsart Netcom?\u201d. Står uret og ingen NC, er du færdig.`;nc=true}
 else{const early=el<120;cls=early?"wait":"warn";ic=early?"\u2026":"!";txt=`FW120 står stadig på <b>${esc(fw.statusTxt)}</b> med temperaturniveau <b>${esc(fw.lvl)}</b>, ${fmtAge(el)} efter afslutningen`+(early?" \u2013 giv den et par minutter":" \u2013 kommandoen ser ikke ud til at være modtaget");again=!early}
 const dh=A.dhw&&D&&D.available?`<div class="chk"><span>\u2022</span>Varmt vand: kommandoen om ${D.normal} \u00b0C er sendt \u2013 kan ikke bekræftes herfra, så kontrollér på FW120's display</div>`:"";
 const ncn=nc?"":`<div class="chk"><span>\u2022</span><b>NetCom:</b> dashboardet kan ikke se, om FW120 er i NetCom-mode. Står der NC på FW120's display, så svar Ja til \u201dAfbryd driftsart Netcom?\u201d</div>`;
 return `<div class="aft${cls==="warn"?" bad":""}"><div class="hol-h">Afslutning sendt kl. ${at} \u2013 tjek FW120's display</div><div class="chk ${cls}"><span>${ic}</span>${txt}</div>${dh}${ncn}`
  +(again?`<div class="actions" style="margin-top:10px"><button class="btn ghost" type="button" id="hagain">Send afslutning igen</button></div>`:"")+`</div>`}
function typing(){const a=document.activeElement;return !!(a&&a.tagName==="INPUT"&&a.type!=="checkbox"&&a.closest("#ctl"))}
async function control(force){
 try{C=await j("api/control_status")}catch(e){$("#ctl").textContent="Fejl: "+e.message;return}
 renderCtl(force)}
/* tegner kun, hvis indholdet er ændret (ingen flimren, og knapper mister ikke et klik), og ikke mens du skriver i et felt */
function renderCtl(force){
 if(!C||(!force&&typing()))return;
 const el=$("#ctl");$("#hh").textContent="Ferietilstand ("+C.holiday_temp+" \u00b0C)";$("#hbadge").innerHTML="";
 const put=h=>{if(el._sig===h)return false;el._sig=h;el.innerHTML=h;return true};
 if(!C.enabled){put(`<div style="font-weight:650">Ferietilstand er slået fra</div><div class="sub" style="margin-top:4px">Sæt en PIN i <code>ht_dashboard.json</code> (<code>"control_pin"</code>) og genstart tjenesten. Så får du her både <b>Start nu</b> og <b>Planlæg start</b>.</div>`);return}
 if(!C.configured){put(`<div style="font-weight:650">Ferietilstand er ikke sat op</div><div class="sub" style="margin-top:4px"><code>holiday_on</code> mangler i <code>ht_dashboard.json</code>. Fjern <code>"actions"</code> fra filen, så bruges standarden (<code>-b frost</code> / <code>-b auto</code>).</div>`);return}
 const D=C.dhw||{available:false};if(dhwChk===null)dhwChk=!!D.available;
 const dhwOn=!!(D.available&&dhwChk);
 const hol=C.holiday,planned=hol&&hol.status==="planned",min=localIn(new Date()),A=!hol?C.after:null;
 /* holdt HT3 op med at levere data omkring det tidspunkt, en kommando blev sendt? Så kan dashboardet ikke se, om den nåede frem. */
 const cmds=[C.last&&C.last.sent!==false?C.last.ts:null,hol&&!planned?hol.start:null,A?A.ts:null].filter(x=>x);
 const frozen=!!(NOW&&NOW.age>120&&cmds.some(t=>NOW.ts>=t-300&&NOW.ts<=t+120));
 $("#hbadge").innerHTML=!hol?`<span class="badge">Ikke aktiv</span>`:planned?`<span class="badge b-plan">Planlagt</span>`:`<span class="badge b-act">${hol.ending?"Afslutter":"Aktiv"}</span>`;
 /* 1. intro + valg */
 const same=D.available&&D.holiday===+C.holiday_temp;
 const intro=dhwOn?(same?`Varme og varmt vand indstilles til ${esc(C.holiday_temp)} \u00b0C`:`Varmen indstilles til ${esc(C.holiday_temp)} \u00b0C og varmt vand til ${D.holiday} \u00b0C`):`Indstilles til ${esc(C.holiday_temp)} \u00b0C`;
 let h=`<div class="vh"><span class="ib lg" style="--a:#e8590c">${svg("case",24)}</span>`
  +`<div class="vh-t"><div class="card-t">Frostsikring mens du er væk</div><div class="sub">${intro} \u2013 med det samme eller på et planlagt tidspunkt.</div></div>`
  +`<div class="seg" role="radiogroup" aria-label="Start">`
  +`<button type="button" role="radio" class="${hmode==="now"?"on":""}" aria-checked="${hmode==="now"}" data-m="now">Start nu</button>`
  +`<button type="button" role="radio" class="${hmode==="plan"?"on":""}" aria-checked="${hmode==="plan"}" data-m="plan">Planlæg start</button></div></div>`;
 if(frozen)h+=`<div class="alertbox"><b>Der er ikke kommet nye data fra HT3 siden kl. ${fmtD(NOW.ts).t}.</b>Det er omkring det tidspunkt, en kommando blev sendt, så dashboardet kan ikke se, om FW120 har modtaget den. Det kan betyde, at <code>ht_proxy</code> er stoppet (se README: <i>ht_proxy går ned, når ht_netclient tilslutter</i>). Er du i tvivl om varmen, så drej FW120's drejeknap til Auto.</div>`;
 /* 2. status med tidslinje */
 if(hol){const a=fmtD(hol.start),u=hol.until?fmtD(hol.until):null,fw=(planned||hol.ending)?null:fwNow();
  h+=`<div class="hol${planned?" plan":""}"><div class="hol-h"><i></i>${planned?"Ferietilstand er planlagt":hol.ending?"Ferietilstand afsluttes":"Ferietilstand er aktiv"}</div>`
   +`<div class="tl"><div class="tl-p"><div class="lbl">${planned?"Starter":"Startet"}</div><div class="tl-d">${a.d}</div><div class="tl-t">${a.t}</div></div><div class="tl-l"></div>`
   +`<div class="tl-p"><div class="lbl">Slutter</div>${u?`<div class="tl-d">${u.d}</div><div class="tl-t">${u.t}</div>`:`<div class="tl-d">Ingen</div><div class="tl-t sm">afslut manuelt</div>`}</div></div>`
   +(fw?(fw.stale?`<div class="chk wait"><span>\u2026</span>FW120-data er forældede (${fmtAge(fw.age)}) \u2013 kan ikke kontrollere, om frostsikringen er slået igennem</div>`
     :fw.ts<hol.start?`<div class="chk wait"><span>\u2026</span>Venter på, at FW120 melder tilbage efter start\u2026</div>`
     :`<div class="chk ${fw.frost?"ok":"wait"}"><span>${fw.frost?"\u2713":"\u2026"}</span>FW120 viser nu: <b>${esc(fw.txt)}</b>${fw.frost?". <b>NC</b> på displayet (\u201dNETCOM AKTIV: FROST\u201d) er forventet og normalt":" \u2013 ikke frostsikring endnu, det kan tage et par minutter"}</div>`):"")
   +(hol.dhw&&D.available?dhwLine(hol,planned,D):"")+`</div>`}
 else if(A)h+=afterCard(A,D);
 /* 3. formular */
 h+=`<div class="panel"><div class="form">`
  +(hmode==="plan"?`<div class="fld"><label for="hstart">Start</label><input id="hstart" type="datetime-local" min="${min}" value="${esc(startVal)}"></div>`:"")
  +`<div class="fld"><label for="huntil">Slut <span class="opt">(valgfrit)</span></label><input id="huntil" type="datetime-local" min="${min}" value="${esc(untilVal)}"><div class="hint">Lad feltet stå tomt for at afslutte manuelt.</div></div>`
  +`<div class="fld"><label for="pin">PIN</label><input id="pin" type="password" inputmode="numeric" autocomplete="off" placeholder="PIN" value="${esc(pin)}"></div>`
  +(D.available?`<div class="fld wide"><label class="ck"><input type="checkbox" id="hdhw" ${dhwChk?"checked":""}><span>Sænk også varmt vand til ${D.holiday} \u00b0C</span></label><div class="hint">Sættes tilbage til ${D.normal} \u00b0C, når ferietilstanden slutter.</div></div>`:"")
  +`</div>`
  +`<div class="actions"><button class="btn" type="button" id="hgo">${hmode==="plan"?"Planlæg ferietilstand":"Start ferietilstand nu"}</button>`
  +`<button class="btn ghost" type="button" id="hoff">${planned?"Annullér plan":"Afslut ferietilstand"}</button></div>`
  +`<div id="msg" class="msg ${msgCls}" role="status" aria-live="polite">${esc(msgTxt)}</div></div>`;
 /* 4. bund */
 const l=C.last;
 h+=`<div class="foot"><div class="sub">${l?`Sidst: <b>${esc(l.label)}</b> ${fmtT(l.ts)} \u2013 ${l.ok?(l.sent===false?"gemt":"kommando sendt, ikke bekræftet af anlægget"):"FEJLEDE"}`:"Ingen kommandoer sendt endnu"}. FW120's egen melding ses i boksene ovenfor.</div>`
  +`<details data-k="info" ${openD.info?"open":""}><summary>Om ferietilstand</summary><p class="sub">Sætter FW120 på frostsikring (iskrystal), som du har målt til ${esc(C.holiday_temp)} \u00b0C. Temperaturen er indstillet på selve FW120 og ændres ikke herfra. Uden sluttidspunkt står varmen på frostsikring, indtil du trykker Afslut. Planlagt start og automatisk slut virker kun, mens dashboardet kører på Pi'en. Tidspunkter er Pi'ens lokale tid. PIN sendes uden kryptering på dit lokale netværk.</p>`
  +`<p class="sub"><b>NetCom-mode:</b> <code>ht_netclient</code> melder sig som et NetCom-modem og sætter FW120 i NetCom-mode. Displayet viser <b>NETCOM AKTIV: FROST</b> (og <b>NC</b>) efter start. Det er forventet. Efter afslutning (<code>-b auto</code>) står regulatoren på Auto, men stadig i NetCom-mode (<b>NETCOM AKTIV: AUTO</b>), og <code>ht_netclient</code> har ingen kommando til at afslutte det. Det gør du på FW120: svar <b>Ja</b> til \u201dAfbryd driftsart Netcom?\u201d. Dashboardet kan ikke se NetCom, så kig på displayet. Nye optagelser fra min egen FW120 tyder på, at <code>-b auto</code> fra normal drift (uret) ikke sætter NetCom, men det er ikke afprøvet bredt.</p>`
  +`<p class="sub"><b>Kontrol:</b> <code>ht_netclient</code> afslutter normalt, også når intet er nået frem til anlægget. Dashboardet siger derfor kun, at en kommando er <i>sendt</i>, og sammenligner bagefter med FW120's egen melding (Frostsikring efter start, Auto efter afslutning). Mangler bekræftelsen, kan du sende afslutningen igen. Er du i tvivl om varmen, så drej drejeknappen på FW120 til Auto.</p>`
  +(D.available?`<p class="sub"><b>Varmt vand:</b> Hvis feltet er afkrydset, sænkes varmtvandets sætpunkt til ${D.holiday} \u00b0C med <code>ht_netclient.py -dhw_temp</code>, og det sættes tilbage til ${D.normal} \u00b0C ved slut. Kommandoen er ikke afprøvet på alle anlæg, og dashboardet kan ikke se, om den virkede, så test den i terminalen først og kontrollér på FW120's display. Står tilbagestillingen på <code>dhw_normal_temp</code> forkert, får du den forkerte varmtvandstemperatur bagefter. Er varmtvandet sænket i længere tid, kan der vokse bakterier i lunkent vand. Lad det løbe varmt igennem, når du kommer hjem.</p>`:"")+`</details>`
  +(lastOut?`<details data-k="out" ${openD.out?"open":""}><summary>Vis svar fra ht_netclient</summary><pre>${esc(lastOut)}</pre></details>`:"")+`</div>`;
 if(!put(h))return;
 el.querySelectorAll("details").forEach(d=>d.addEventListener("toggle",()=>{openD[d.dataset.k]=d.open}));
 el.querySelectorAll(".seg button").forEach(b=>b.onclick=()=>{hmode=b.dataset.m;showMsg("","");renderCtl(true)});
 const hs=el.querySelector("#hstart");if(hs)hs.oninput=e=>{startVal=e.target.value};
 el.querySelector("#huntil").oninput=e=>{untilVal=e.target.value};
 el.querySelector("#pin").oninput=e=>{pin=e.target.value;sessionStorage.setItem("ht_pin",pin)};
 const hd=el.querySelector("#hdhw");if(hd)hd.onchange=e=>{dhwChk=e.target.checked;renderCtl(true)};
 const ha=el.querySelector("#hagain");if(ha)ha.onclick=()=>send("again");
 el.querySelector("#hgo").onclick=()=>send(hmode);el.querySelector("#hoff").onclick=()=>send("off");
}
async function send(mode){
 if(!pin){showMsg("Indtast PIN først.","err");const p=$("#pin");if(p)p.focus();return}
 if(mode==="plan"){if(!startVal){showMsg("Vælg et starttidspunkt for at planlægge.","err");const p=$("#hstart");if(p)p.focus();return}
  if(new Date(startVal)<=new Date()){showMsg("Starttidspunktet ligger i fortiden. Vælg et senere tidspunkt, eller brug Start nu.","err");return}}
 const ends=mode==="now"||mode==="plan";
 if(untilVal&&ends&&new Date(untilVal)<=new Date(mode==="plan"?startVal:Date.now())){showMsg("Sluttidspunktet skal ligge efter starten.","err");return}
 const D=C.dhw||{available:false},dh=!!(D.available&&dhwChk),dtxt=dh?" Varmt vand sænkes til "+D.holiday+" \u00b0C og sættes tilbage til "+D.normal+" \u00b0C ved slut.":"";
 let q,body;
 if(mode==="now"){q="Start ferietilstand nu (frostsikring "+C.holiday_temp+" \u00b0C)"+(untilVal?" indtil "+fmtIn(untilVal):", uden automatisk afslutning")+"?"+dtxt;body={action:"holiday_on",until:untilVal||null,dhw:dh}}
 else if(mode==="plan"){q="Planlæg ferietilstand fra "+fmtIn(startVal)+(untilVal?" til "+fmtIn(untilVal):", uden automatisk afslutning")+"?"+dtxt;body={action:"holiday_on",start:startVal,until:untilVal||null,dhw:dh}}
 else if(mode==="again"){const A=C.after||{};q="Send afslutningen igen (FW120 til Auto"+(A.dhw&&D.available?" og varmt vand til "+D.normal+" \u00b0C":"")+")?";body={action:"holiday_off"}}
 else{const pl=C.holiday&&C.holiday.status==="planned",hd=C.holiday&&C.holiday.dhw&&D.available;
  q=pl?"Annullér den planlagte ferietilstand?":"Afslut ferietilstand og sæt FW120 tilbage på automatik"+(hd?" og varmt vand tilbage til "+D.normal+" \u00b0C":"")+"?\n\nBagefter: Står der NC på FW120's display, så svar Ja til \u201dAfbryd driftsart Netcom?\u201d.";body={action:"holiday_off"}}
 if(!confirm(q))return;
 showMsg("Sender…","");lastOut="";
 try{const r=await post(body);lastOut=r.output||"";
  const base=!r.ok?"FEJL fra ht_netclient \u2013 se svaret nedenfor."
   :mode==="now"?"Kommandoerne er sendt"+(dh?" (også varmt vand, som du selv skal kontrollere på FW120's display)":"")+", men ikke bekræftet af anlægget. Kontrollér i boksen ovenfor, at FW120 skifter til frostsikring (kan tage et par minutter)."
   :mode==="plan"?"Ferietilstand planlagt."
   :C.holiday&&C.holiday.status==="planned"?"Planen er annulleret."
   :"Afslutningen er sendt, men ikke bekræftet af anlægget. VIGTIGT: Kig på FW120's display. Står der NC eller NETCOM AKTIV, så svar Ja til \u201dAfbryd driftsart Netcom?\u201d (dashboardet kan ikke se NetCom).";
  if(r.warn)showMsg(base+"\n"+r.warn,"err");else showMsg(base,!r.ok?"err":(mode==="plan"||C.holiday&&C.holiday.status==="planned")?"ok":"note");
  if(r.ok&&ends){startVal="";untilVal="";if(mode==="plan")hmode="now"}}
 catch(e){showMsg(e.message,"err")}
 control(true)}

/* ---------------- faner ---------------- */
function showTab(t){const g=t==="graf";$("#tab-over").hidden=g;$("#tab-graf").hidden=!g;
 [["over",!g],["graf",g]].forEach(([k,on_])=>{const b=$("#mt-"+k);b.classList.toggle("on",on_);b.setAttribute("aria-selected",String(on_))});
 sessionStorage.setItem("ht_tab",t);if(g)charts()}
$("#mt-over").onclick=()=>showTab("over");$("#mt-graf").onclick=()=>showTab("graf");
showTab(sessionStorage.getItem("ht_tab")==="graf"?"graf":"over");
tabs();live();hist();control();hcLive();setInterval(hcLive,10000);setInterval(live,5000);setInterval(hist,60000);setInterval(()=>control(),10000);window.addEventListener("resize",charts);
</script></body></html>"""


def make_handler(cfg):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urlparse(self.path)
            try:
                if u.path in ("/", "/index.html"):
                    self._send(200, HTML, "text/html; charset=utf-8")
                elif u.path == "/api/now":
                    self._send(200, json.dumps(api_now(cfg)), "application/json")
                elif u.path == "/api/history":
                    self._send(200, json.dumps(api_history(cfg, parse_qs(u.query).get("range", ["24h"])[0])), "application/json")
                elif u.path == "/api/hc":
                    self._send(200, json.dumps(api_hc(cfg)), "application/json")
                elif u.path == "/api/control_status":
                    self._send(200, json.dumps(api_control_status(cfg)), "application/json")
                else:
                    self._send(404, "Not found", "text/plain")
            except Exception as e:                                # noqa
                self._send(500, json.dumps({"error": str(e)}), "application/json")

        def do_POST(self):
            u = urlparse(self.path)
            try:
                if u.path != "/api/control":
                    return self._send(404, "Not found", "text/plain")
                if not control_enabled(cfg):
                    raise ControlError("403|Ferietilstand er slået fra (sæt control_pin i ht_dashboard.json).")
                n = int(self.headers.get("Content-Length") or 0)
                if n > 2048:
                    raise ControlError("400|For stor forespørgsel.")
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                except ValueError:
                    raise ControlError("400|Ugyldig forespørgsel.")
                check_pin(cfg, self.client_address[0], self.headers.get("X-Pin"))
                action = body.get("action")
                if action == "ping":
                    return self._send(200, json.dumps({"ok": True}), "application/json")
                st_, un_ = body.get("start"), body.get("until")
                if (st_ is not None and not isinstance(st_, str)) or (un_ is not None and not isinstance(un_, str)):
                    raise ControlError("400|Ugyldig forespørgsel.")
                dhw = body.get("dhw", False)
                if not isinstance(dhw, bool):
                    raise ControlError("400|Ugyldig forespørgsel.")
                ok, out, warn = do_action(cfg, action, st_ or None, un_ or None, dhw)
                self._send(200, json.dumps({"ok": ok, "output": out, "warn": warn}), "application/json")
            except ControlError as e:
                code, _, msg = str(e).partition("|")
                self._send(int(code) if code.isdigit() else 400, json.dumps({"error": msg or str(e)}), "application/json")
            except Exception as e:                                # noqa
                self._send(500, json.dumps({"error": str(e)}), "application/json")
    return H


def cmd_run(cfg):
    open_db(cfg).close()
    stop = threading.Event()
    threading.Thread(target=collector, args=(cfg, stop), daemon=True).start()
    if control_enabled(cfg):
        threading.Thread(target=scheduler, args=(cfg, stop), daemon=True).start()
        ctl_log(cfg, "Ferietilstand AKTIV (netclient=%s)" % cfg["netclient"])
        d = dhw_info(cfg)
        if cfg.get("holiday_dhw") and not d["available"]:
            ctl_log(cfg, "ADVARSEL: varmt vand i ferietilstand er ikke tilgængeligt: %s" % d["problem"])
    srv = ThreadingHTTPServer((cfg["host"], cfg["port"]), make_handler(cfg))
    print("Dashboard: http://%s:%d" % (cfg["host"], cfg["port"]), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    stop.set()
    return 0


if __name__ == "__main__":
    c = load_cfg()
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    sys.exit(cmd_discover(c) if mode == "discover" else cmd_run(c) if mode == "run" else print(__doc__) or 1)
