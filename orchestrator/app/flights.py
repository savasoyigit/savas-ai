"""
Flight watches (Ares track_flight / untrack_flight).

The orchestrator only keeps the watch; automations/track_flights.py follows
the aircraft and sends the pushes. The live ADS-B feed names a flight by its
ICAO callsign (DAL195), while people usually write the IATA flight number
(DL195), so the common airlines are mapped.
"""

import re

# IATA airline designator -> ICAO, for the airlines a Turkish user meets most.
IATA_TO_ICAO = {
    "TK": "THY", "PC": "PGT", "AJ": "AJA", "XQ": "SXS", "VF": "TKJ", "XC": "CAI",
    "DL": "DAL", "AA": "AAL", "UA": "UAL", "B6": "JBU", "WN": "SWA", "AC": "ACA",
    "LH": "DLH", "BA": "BAW", "AF": "AFR", "KL": "KLM", "LX": "SWR", "OS": "AUA",
    "SN": "BEL", "AZ": "ITY", "IB": "IBE", "VY": "VLG", "TP": "TAP", "SK": "SAS",
    "AY": "FIN", "LO": "LOT", "A3": "AEE", "FR": "RYR", "U2": "EZY", "W6": "WZZ",
    "EK": "UAE", "QR": "QTR", "EY": "ETD", "SV": "SVA", "MS": "MSR", "RJ": "RJA",
    "SQ": "SIA", "CX": "CPA", "NH": "ANA", "JL": "JAL", "KE": "KAL", "QF": "QFA",
}

ICAO_CALLSIGN = re.compile(r"^[A-Z]{3}[0-9][0-9A-Z]{0,3}$")
IATA_FLIGHT = re.compile(r"^([A-Z0-9]{2})([0-9]{1,4}[A-Z]?)$")
ANY_CALLSIGN = re.compile(r"^[A-Z0-9]{2,8}$")


def normalize_callsign(text: str) -> str:
    """'dl 195' -> 'DAL195', 'THY1' stays; ValueError for anything else."""
    raw = re.sub(r"[\s-]+", "", str(text or "")).upper()
    if ICAO_CALLSIGN.match(raw):
        return raw
    match = IATA_FLIGHT.match(raw)
    if match and match.group(1) in IATA_TO_ICAO:
        return IATA_TO_ICAO[match.group(1)] + match.group(2).lstrip("0")
    if ANY_CALLSIGN.match(raw):
        # Private and military callsigns (TCABC, RCH123) are used as written.
        return raw
    raise ValueError(f"Not a flight number or callsign: {text!r}")
