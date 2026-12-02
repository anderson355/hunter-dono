#!/usr/bin/env python3
"""Normalize an authorized OLX export into data/leads.json and leads.csv.

This program deliberately does not visit OLX or fetch listing pages. OLX's
published terms restrict web crawling and reuse of listing content without
prior express authorization. Supply only data you are authorized to process.

Accepted input: a UTF-8 CSV file, or a JSON file containing a list of ads (or
an object with an `ads`, `leads`, `results`, or `data` list).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


DEFAULT_CITY = "Três Corações"
DEFAULT_STATE = "MG"
FIELDS = [
    "ID", "Titulo", "Preco", "Bairro", "Cidade", "Tipo", "Descricao",
    "Link", "Imagem", "Foto",
]
BROKER_TERMS = re.compile(
    r"\b(?:creci|corretor(?:a|es|as)?|corretagem|imobiliari[ao]s?|"
    r"consultor(?:a)?\s+imobiliario)\b",
    re.IGNORECASE,
)
TRACKING_KEYS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term",
    "utm_content", "gclid", "fbclid",
}

# Source field aliases. Values are copied from the authorized source; missing
# information stays blank and is never guessed from the title or location URL.
ALIASES = {
    "id": ("ID", "id", "ad_id", "listing_id", "codigo", "Código"),
    "title": ("Titulo", "Título", "title", "titulo", "name", "nome"),
    "price": ("Preco", "Preço", "price", "preco", "valor"),
    "neighborhood": ("Bairro", "neighborhood", "bairro"),
    "city": ("Cidade", "city", "cidade", "municipality", "municipio"),
    "state": ("Estado", "state", "uf"),
    "kind": ("Tipo", "type", "tipo", "category", "categoria"),
    "description": (
        "Descricao", "Descrição", "description", "descricao", "body", "text"
    ),
    "link": ("Link", "link", "url", "permalink", "href"),
    "image": (
        "Imagem", "Foto", "image", "photo", "foto", "image_url", "thumbnail"
    ),
    "seller": ("Vendedor", "seller", "seller_name", "anunciante", "autor"),
    "agency": ("Imobiliaria", "Imobiliária", "agency", "broker", "creci"),
}


def fold(value: Any) -> str:
    value = str(value or "").strip().casefold()
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(ch)
    )


def text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value).strip()


def first(record: dict[str, Any], field: str) -> str:
    # Case/diacritic-insensitive key matching makes CSV headers less brittle.
    normalized = {
        fold(key): value
        for key, value in record.items()
        if key is not None
    }
    for alias in ALIASES[field]:
        key = fold(alias)
        if key in normalized and text(normalized[key]):
            return text(normalized[key])
    return ""


def canonical_link(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if value.startswith("//"):
        value = "https:" + value
    elif value.startswith("/"):
        value = "https://www.olx.com.br" + value

    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""

    # Keep the listing path and meaningful query values; drop common
    # analytics parameters so the same ad has the same stable key.
    query = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if key.casefold() not in TRACKING_KEYS
    ]
    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        urlencode(query),
        "",
    ))


def stable_id(source_id: str, link: str) -> str:
    raw_id = source_id.strip()
    if raw_id:
        # Prefer the listing's own identifier when present in the export.
        if raw_id.casefold().startswith("olx-"):
            raw_id = raw_id[4:]
        safe_id = re.sub(r"[^A-Za-z0-9_-]+", "", raw_id)
        if safe_id:
            return "OLX-" + safe_id

    if not link:
        return ""

    digest = hashlib.sha256(link.encode("utf-8")).hexdigest()[:20]
    return "OLX-" + digest


def is_broker_listing(record: dict[str, Any]) -> bool:
    # Broker disclosures may appear in the title, description, seller label,
    # agency field, or seller-type field. Ignore URLs and image filenames.
    evidence = " ".join(
        first(record, name)
        for name in ("title", "description", "seller", "agency")
    )
    evidence += " " + " ".join(
        text(value)
        for key, value in record.items()
        if fold(key) in {
            "seller_type", "tipo_vendedor", "tipo de vendedor", "account_type"
        }
    )
    return bool(BROKER_TERMS.search(fold(evidence)))


def location_matches(
    record: dict[str, Any], city: str, state: str
) -> bool:
    source_city = first(record, "city")
    source_state = first(record, "state")

    # If location is absent, leave it unknown. Exclude known mismatches
    # rather than assigning the target city to the ad.
    if (
        source_city
        and fold(city) not in fold(source_city)
        and fold(source_city) not in fold(city)
    ):
        return False
    if source_state and fold(state) != fold(source_state):
        return False
    return True


def normalize(
    record: dict[str, Any], city: str, state: str
) -> dict[str, str] | None:
    if is_broker_listing(record) or not location_matches(record, city, state):
        return None

    link = canonical_link(first(record, "link"))
    # Require the actual listing link. Never invent an ID from a row number,
    # title, or test data.
    if not link:
        return None

    listing_id = stable_id(first(record, "id"), link)
    image = first(record, "image")

    return {
        "ID": listing_id,
        "Titulo": first(record, "title"),
        "Preco": first(record, "price"),
        "Bairro": first(record, "neighborhood"),
        "Cidade": first(record, "city"),
        "Tipo": first(record, "kind"),
        "Descricao": first(record, "description"),
        "Link": link,
        "Imagem": image,
        "Foto": image,
    }


def load_records(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.casefold()

    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return [dict(row) for row in csv.DictReader(handle)]

    if suffix == ".json":
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)

        if isinstance(payload, list):
            records = payload
        elif isinstance(payload, dict):
            records = next(
                (
                    payload[key]
                    for key in ("ads", "leads", "results", "data")
                    if isinstance(payload.get(key), list)
                ),
                None,
            )
            if records is None:
                raise ValueError(
                    "O JSON deve conter uma lista ou uma lista em "
                    "ads/leads/results/data."
                )
        else:
            raise ValueError("O JSON deve conter uma lista de anúncios.")

        if not all(isinstance(item, dict) for item in records):
            raise ValueError("Cada item da lista JSON precisa ser um objeto.")
        return records

    raise ValueError("Formato não suportado. Use um arquivo .csv ou .json.")


def process(
    records: Iterable[dict[str, Any]], city: str, state: str
) -> tuple[list[dict[str, str]], dict[str, int]]:
    by_id: dict[str, dict[str, str]] = {}
    seen_links: set[str] = set()
    stats = {
        "lidos": 0,
        "descartados_corretor": 0,
        "descartados_local": 0,
        "sem_link": 0,
        "duplicados": 0,
    }

    for record in records:
        stats["lidos"] += 1

        if is_broker_listing(record):
            stats["descartados_corretor"] += 1
            continue

        if not location_matches(record, city, state):
            stats["descartados_local"] += 1
            continue

        normalized = normalize(record, city, state)
        if normalized is None:
            stats["sem_link"] += 1
            continue

        key = normalized["ID"]
        if key in by_id or normalized["Link"] in seen_links:
            stats["duplicados"] += 1
            continue

        by_id[key] = normalized
        seen_links.add(normalized["Link"])

    return list(by_id.values()), stats


def write_outputs(
    leads: list[dict[str, str]], output_dir: Path
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    json_path = output_dir / "leads.json"
    csv_path = output_dir / "leads.csv"
    json_tmp = output_dir / "leads.json.tmp"
    csv_tmp = output_dir / "leads.csv.tmp"

    try:
        with json_tmp.open("w", encoding="utf-8", newline="") as handle:
            json.dump(leads, handle, ensure_ascii=False, indent=2)
            handle.write("\n")

        with csv_tmp.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=FIELDS, extrasaction="ignore"
            )
            writer.writeheader()
            writer.writerows(leads)

        json_tmp.replace(json_path)
        csv_tmp.replace(csv_path)
    finally:
        json_tmp.unlink(missing_ok=True)
        csv_tmp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Normaliza uma exportação autorizada para JSON e CSV; "
            "não acessa a OLX."
        )
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Arquivo CSV ou JSON obtido por exportação/integração autorizada",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data"),
        help="Pasta de saída (padrão: data/)",
    )
    parser.add_argument(
        "--city",
        default=DEFAULT_CITY,
        help="Cidade alvo; localizações conhecidas incompatíveis são descartadas",
    )
    parser.add_argument(
        "--state",
        default=DEFAULT_STATE,
        help="UF alvo; localizações conhecidas incompatíveis são descartadas",
    )
    args = parser.parse_args(argv)

    try:
        records = load_records(args.input)
        leads, stats = process(records, args.city, args.state)
        write_outputs(leads, args.out_dir)
    except (OSError, json.JSONDecodeError, csv.Error, ValueError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2

    print(
        f"Processados: {stats['lidos']} | exportados: {len(leads)} | "
        f"corretores/imobiliárias: {stats['descartados_corretor']} | "
        f"local incompatível: {stats['descartados_local']} | "
        f"sem link válido: {stats['sem_link']} | "
        f"duplicados: {stats['duplicados']}"
    )
    print(f"Arquivos gravados em: {args.out_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())