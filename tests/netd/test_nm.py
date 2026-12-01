"""nmcli-Backend ohne echtes nmcli: Parser und genau die Argumentlisten, die ausgeführt würden."""

import asyncio

from gametable.netd.nm import AP_PROFILE, NmBackend, parse_scan, profile_name, split_terse


def test_split_terse_handles_escaped_colons():
    assert split_terse(r"My\:Net:80:WPA2") == ["My:Net", "80", "WPA2"]
    assert split_terse(r"Back\\slash:5:") == ["Back\\slash", "5", ""]


def test_parse_scan_dedupes_and_sorts():
    out = "Heim:40:WPA2\nHeim:75:WPA2\n:90:WPA2\nCafe:60:\nGast:20:--\n"
    nets = parse_scan(out)
    assert [(n.ssid, n.signal, n.secure) for n in nets] == [("Heim", 75, True), ("Cafe", 60, False), ("Gast", 20, False)]


class Recorder:
    def __init__(self, replies=None):
        self.calls = []
        self.replies = replies or {}

    async def __call__(self, args):
        self.calls.append(args)
        for key, reply in self.replies.items():
            if key in " ".join(args):
                return reply
        return 0, "", ""


def test_connect_uses_argument_list_without_shell():
    rec = Recorder()
    ok, err = asyncio.run(NmBackend(rec).connect_new('Heim; rm -rf /', "pass word$(x)", 30))
    assert ok and err is None
    connect = next(c for c in rec.calls if "connect" in c and "wifi" in c)
    # SSID und Passwort sind je EIN Argument – keine Shell wertet sie aus
    assert connect[connect.index("connect") + 1] == "Heim; rm -rf /"
    assert connect[connect.index("password") + 1] == "pass word$(x)"
    assert connect[-2:] == ["name", profile_name("Heim; rm -rf /")]
    assert profile_name("Heim; rm -rf /") == "gametable-wifi-Heim__rm_-rf__"


def test_failed_connect_deletes_profile_and_explains():
    rec = Recorder({"wifi connect": (4, "", "Error: Connection activation failed: Secrets were required, but not provided.")})
    ok, err = asyncio.run(NmBackend(rec).connect_new("Heim", "falschfalsch", 30))
    assert not ok and err == "Passwort falsch"
    assert rec.calls[-1] == ["connection", "delete", profile_name("Heim")]


def test_hotspot_profile_is_created_once():
    rec = Recorder({"-f NAME connection show": (0, "netplan-wlan0-Heim\n", "")})
    asyncio.run(NmBackend(rec).start_hotspot("GameTable"))
    add = next(c for c in rec.calls if c[:2] == ["connection", "add"])
    assert AP_PROFILE in add and "ap" in add and "shared" in add and "GameTable" in add
    assert ["connection", "up", AP_PROFILE] in rec.calls


def test_status_ignores_own_hotspot():
    rec = Recorder({"device show": (0, "GENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:gametable-ap\nIP4.ADDRESS[1]:10.42.0.1/24\n", "")})
    st = asyncio.run(NmBackend(rec).status())
    assert not st.connected


def test_status_connected_station():
    rec = Recorder({"device show": (0, "GENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:netplan-wlan0-Heim\nIP4.ADDRESS[1]:192.168.1.7/24\n", ""),
                    "802-11-wireless.ssid": (0, "Heim\n", "")})
    st = asyncio.run(NmBackend(rec).status())
    assert st.connected and st.ssid == "Heim" and st.ip == "192.168.1.7"
