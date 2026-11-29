"""
Anonymise Cosmovision 'Reporte de Servicios' snapshots (CA2 prototype data).

Input : data/raw/<YYYY-MM>/<sector>[_<agency>].xlsx   (row 1 = title, row 2 = headers)
Output: data/processed/<YYYY-MM>/<same name>.csv       (anonymised, never committed)
Maps  : ../_private_mappings/*.csv                     (OUTSIDE the repo, never shared)

- Drops direct identifiers (names, phones, DPI/NIT, address, e-mail, GPS, MACs, ...)
- Abonado  -> anon_id        (random, same ID for the same customer in every month)
- Cobrador -> collector_code (C01, C02, ...)
- Sub-Área -> subarea_code   (SA001, ...)
- Dirección -> address_code  (ADR00001, ...) so equal addresses can be compared without revealing them
- Servicio (service number per customer) is kept
- Rolling balance columns renamed relative to the report month:
  Saldo -> saldo_total, '<Mon>+' -> saldo_m3plus, then saldo_m2, saldo_m1, saldo_m0 (current)
- Adds: cycle (YYYY-MM), sector, agency

Usage: python scripts/anonymise.py            # all months
       python scripts/anonymise.py 2026-06    # one or more months
"""
import random, sys
from pathlib import Path
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
RAW, OUT = REPO / "data" / "raw", REPO / "data" / "processed"
MAPS = REPO.parent / "_private_mappings"

DROP = ["Nombre", "Comercial", "NIT", "Nombre a Facturar", "DPI", "Teléfono", "Teléfono 2",
        "Correo", "Dirección", "Activo", "Mes Cobra", "Dirección Fiscal",
        "Referencia", "NIS/Contador", "Poste", "Marchamo", "Nodo", "Tap", "MAC Address",
        "MAC Caja", "MAC Teléfono", "MAC Router", "No. Teléfono", "Latitud", "Longitud"]
RENAME = {"Servicio": "servicio", "Estado": "estado", "Área": "area", "Plan": "plan", "Cuota": "cuota",
          "TVs Ad.": "tvs_adicionales", "Cuota Ad.": "cuota_adicional",
          "F. Alta": "fecha_alta", "F. Baja": "fecha_baja", "F. Reinst.": "fecha_reinstalacion",
          "Últ. Pago": "ultimo_pago", "Día Instalacion": "dia_instalacion", "Día Pago": "dia_pago",
          "Año Pagado": "anio_pagado", "Mes Pagado": "mes_pagado", "F. Visita": "fecha_visita"}
_rng = random.SystemRandom()


def load_map(name):
    p = MAPS / f"{name}.csv"
    return dict(pd.read_csv(p, dtype=str).values) if p.exists() else {}


def extend_map(mapping, values, prefix, width):
    new = sorted({v for v in values if v and v not in mapping})
    _rng.shuffle(new)
    used = {int(c[len(prefix):]) for c in mapping.values()}
    pool = [i for i in range(1, 10 ** width) if i not in used]
    for v, i in zip(new, _rng.sample(pool, len(new))):
        mapping[v] = f"{prefix}{i:0{width}d}"
    return mapping


def save_map(name, mapping, col):
    MAPS.mkdir(exist_ok=True)
    pd.DataFrame(list(mapping.items()), columns=[col, "code"]).to_csv(MAPS / f"{name}.csv", index=False)


def read_report(path):
    df = pd.read_excel(path, header=1, dtype=str)
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() for c in df.columns]
    saldo = [c for c in df.columns if c.startswith("Saldo")]
    assert saldo[0] == "Saldo" and saldo[1].endswith("+") and len(saldo) == 5, f"{path}: {saldo}"
    df = df.rename(columns=dict(zip(saldo, ["saldo_total", "saldo_m3plus", "saldo_m2", "saldo_m1", "saldo_m0"])))
    for c in ["Abonado", "Cobrador", "Sub-Área"]:
        df[c] = df[c].str.strip()
    df["Dirección"] = df["Dirección"].str.lower().str.split().str.join(" ")   # normalise case/spaces
    return df


def main(months):
    files = sorted(f for m in months for f in (RAW / m).glob("*.xlsx") if not f.name.startswith("~$"))
    frames = [(f, read_report(f)) for f in files]
    ids, cols, subs, adrs = load_map("abonado"), load_map("cobrador"), load_map("subarea"), load_map("direccion")
    for _, df in frames:
        extend_map(ids, df["Abonado"].dropna(), "A", 5)
        extend_map(cols, df["Cobrador"].dropna(), "C", 2)
        extend_map(subs, df["Sub-Área"].dropna(), "SA", 3)
        extend_map(adrs, df["Dirección"].dropna(), "ADR", 5)
    save_map("abonado", ids, "abonado"); save_map("cobrador", cols, "cobrador"); save_map("subarea", subs, "subarea"); save_map("direccion", adrs, "direccion")

    for f, df in frames:
        out = df.drop(columns=[c for c in DROP if c in df.columns]).rename(columns=RENAME)
        out.insert(0, "anon_id", df["Abonado"].map(ids))
        out["collector_code"] = df["Cobrador"].map(cols)
        out["subarea_code"] = df["Sub-Área"].map(subs)
        out["address_code"] = df["Dirección"].map(adrs)
        out = out.drop(columns=["Abonado", "Cobrador", "Sub-Área"])
        sector, _, agency = f.stem.partition("_")
        out.insert(1, "cycle", f.parent.name)
        out.insert(2, "sector", sector)
        out.insert(3, "agency", agency or sector)
        leaked = set(DROP + ["Abonado", "Cobrador", "Sub-Área"]) & set(out.columns)
        assert not leaked, f"identifier columns left: {leaked}"
        dest = OUT / f.parent.name / f"{f.stem}.csv"
        dest.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(dest, index=False)
        print(f"{f.parent.name}/{f.name:28s} rows={len(out):5d}  missing_id={out['anon_id'].isna().sum()}")


if __name__ == "__main__":
    main(sys.argv[1:] or sorted(p.name for p in RAW.glob("20??-??") if p.is_dir()))
