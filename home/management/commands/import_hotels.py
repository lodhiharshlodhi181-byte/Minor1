from collections import OrderedDict, Counter
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote, urlparse
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from home.models import Hotel, HotelOffer

MAIN_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DOC_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
EXCEL_EPOCH = datetime(1899, 12, 30)

CITY_HINTS = {
    "Bhopal": ("bhopal",),
    "Jabalpur": ("jabalpur",),
    "Lucknow": ("lucknow", "hazratganj", "gomti nagar", "kathauta"),
    "Ujjain": ("ujjain",),
}


class Command(BaseCommand):
    help = "Import ranked hotels and their booking offers from an .xlsx workbook."

    def add_arguments(self, parser):
        parser.add_argument("workbook", type=Path)

    @transaction.atomic
    def handle(self, *args, **options):
        workbook_path = options["workbook"]
        if not workbook_path.is_file():
            raise CommandError(f"Workbook not found: {workbook_path}")

        try:
            rows = read_workbook(workbook_path)
        except (OSError, BadZipFile, ET.ParseError, KeyError) as error:
            raise CommandError(f"Could not read the Excel workbook: {error}") from error

        grouped_rows = OrderedDict()
        for row in rows:
            hotel_name = (row.get("hotel") or "").strip()
            if hotel_name:
                grouped_rows.setdefault(hotel_name.casefold(), []).append(row)

        if not grouped_rows:
            raise CommandError("The workbook contains no hotel rows.")

        groups = list(grouped_rows.values())
        cities = [infer_city(group) for group in groups]
        for index, city in enumerate(cities):
            if city is None and 0 < index < len(cities) - 1:
                previous_city = cities[index - 1]
                next_city = cities[index + 1]
                if previous_city and previous_city == next_city:
                    cities[index] = previous_city

        unresolved = [
            group[0].get("hotel", "").strip()
            for group, city in zip(groups, cities)
            if not city
        ]
        if unresolved:
            raise CommandError(
                "Could not infer a city for: " + ", ".join(unresolved)
            )

        hotel_count = 0
        offer_count = 0
        skipped_links = 0
        imported_by_city = Counter()

        for group, city in zip(groups, cities):
            hotel_name = group[0]["hotel"].strip()
            ranks = {parse_rank(row.get("rank")) for row in group}
            if len(ranks) != 1:
                raise CommandError(f"Conflicting ranks for {hotel_name}.")
            rank = ranks.pop()

            hotel, created = Hotel.objects.update_or_create(
                name=hotel_name,
                city=city,
                defaults={"rank": rank},
            )
            hotel_count += int(created)
            imported_by_city[city] += int(created)

            for row in group:
                url = (row.get("url") or "").strip()
                parsed_url = urlparse(url)
                if parsed_url.scheme.lower() != "https" or not parsed_url.netloc:
                    skipped_links += bool(url)
                    continue

                _, offer_created = HotelOffer.objects.update_or_create(
                    hotel=hotel,
                    url=url,
                    defaults={
                        "provider": (row.get("provider") or "").strip(),
                        "price_per_night": parse_price(row.get("price")),
                        "check_in": parse_excel_date(row.get("check_in")),
                        "check_out": parse_excel_date(row.get("check_out")),
                    },
                )
                offer_count += int(offer_created)

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {hotel_count} new hotels and {offer_count} new booking offers."
            )
        )
        for city, count in sorted(imported_by_city.items()):
            self.stdout.write(f"{city}: {count} hotels")
        if skipped_links:
            self.stdout.write(f"Skipped {skipped_links} non-HTTPS or invalid links.")


def read_workbook(path):
    with ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        first_sheet = workbook.find(f"{MAIN_NS}sheets/{MAIN_NS}sheet")
        if first_sheet is None:
            raise CommandError("The workbook has no worksheets.")

        relationship_id = first_sheet.get(f"{DOC_REL_NS}id")
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        relationship = next(
            (
                item for item in relationships.findall(f"{PKG_REL_NS}Relationship")
                if item.get("Id") == relationship_id
            ),
            None,
        )
        if relationship is None:
            raise CommandError("Could not locate the first worksheet.")

        target = relationship.get("Target", "")
        sheet_path = (
            target.lstrip("/")
            if target.startswith("/")
            else posixpath.normpath(posixpath.join("xl", target))
        )
        worksheet = ET.fromstring(archive.read(sheet_path))
        shared_strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared_strings = [
                "".join(node.text or "" for node in item.findall(f".//{MAIN_NS}t"))
                for item in shared_root.findall(f"{MAIN_NS}si")
            ]

        table = []
        for row in worksheet.findall(f".//{MAIN_NS}sheetData/{MAIN_NS}row"):
            cells = {}
            for cell in row.findall(f"{MAIN_NS}c"):
                index = column_index(cell.get("r", ""))
                if cell.get("t") == "inlineStr":
                    value = "".join(
                        node.text or ""
                        for node in cell.findall(f".//{MAIN_NS}t")
                    )
                else:
                    value_node = cell.find(f"{MAIN_NS}v")
                    value = value_node.text if value_node is not None else ""
                    if cell.get("t") == "s" and value:
                        value = shared_strings[int(value)]
                cells[index] = value
            table.append(cells)

    if not table:
        return []

    headers = {
        index: normalize_header(value)
        for index, value in table[0].items()
    }
    column_names = {
        "rank": "rank",
        "hotel": "hotel",
        "city": "city",
        "checkin": "check_in",
        "checkout": "check_out",
        "website": "provider",
        "pagelink": "url",
        "price": "price",
    }
    missing = {
        "rank", "hotel", "website", "pagelink", "price"
    } - set(headers.values())
    if missing:
        raise CommandError(
            "Missing required spreadsheet columns: " + ", ".join(sorted(missing))
        )

    rows = []
    for cells in table[1:]:
        row = {
            column_names[header]: cells.get(index, "")
            for index, header in headers.items()
            if header in column_names
        }
        if row.get("hotel"):
            rows.append(row)
    return rows


def column_index(reference):
    letters = "".join(character for character in reference if character.isalpha())
    index = 0
    for letter in letters.upper():
        index = index * 26 + ord(letter) - ord("A") + 1
    return index - 1


def normalize_header(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def infer_city(group):
    provided = {
        str(row.get("city") or "").strip()
        for row in group
        if str(row.get("city") or "").strip()
    }
    if len(provided) == 1:
        return provided.pop()
    if len(provided) > 1:
        raise CommandError(
            f"Conflicting city values for {group[0].get('hotel', '').strip()}."
        )

    evidence = " ".join(
        unquote(unquote(" ".join(
            str(row.get(field) or "")
            for field in ("hotel", "provider", "url")
        ))).casefold()
        for row in group
    )
    matches = [
        city for city, hints in CITY_HINTS.items()
        if any(hint in evidence for hint in hints)
    ]
    if len(matches) > 1:
        raise CommandError(
            f"Conflicting city hints for {group[0].get('hotel', '').strip()}."
        )
    return matches[0] if matches else None


def parse_rank(value):
    try:
        rank = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise CommandError(f"Invalid hotel rank: {value!r}")
    if rank <= 0 or rank != rank.to_integral_value():
        raise CommandError(f"Invalid hotel rank: {value!r}")
    return int(rank)


def parse_price(value):
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace(",", "").replace("₹", "").replace("INR", "").strip()
    match = re.search(r"-?\d+(?:\.\d+)?", normalized)
    if not match:
        return None
    try:
        price = Decimal(match.group())
    except InvalidOperation:
        return None
    return price if price > 0 else None


def parse_excel_date(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return (EXCEL_EPOCH + timedelta(days=float(text))).date()
    except (ValueError, OverflowError):
        pass
    for date_format in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    return None
