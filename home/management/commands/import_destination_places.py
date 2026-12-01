from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
import posixpath
import re
from urllib.parse import urlparse
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from home.destination_data import normalize_destination
from home.models import DestinationPlace


MAIN_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DOC_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


class Command(BaseCommand):
    help = "Import destination places and their image links from an .xlsx workbook."

    def add_arguments(self, parser):
        parser.add_argument("workbook", type=Path)

    @transaction.atomic
    def handle(self, *args, **options):
        workbook_path = options["workbook"]
        if not workbook_path.is_file():
            raise CommandError(f"Workbook not found: {workbook_path}")

        try:
            rows = read_workbook(workbook_path)
        except (OSError, BadZipFile, ET.ParseError, KeyError, ValueError) as error:
            raise CommandError(f"Could not read the Excel workbook: {error}") from error

        if not rows:
            raise CommandError("The workbook contains no destination places.")

        created_count = 0
        updated_count = 0
        imported_by_destination = Counter()
        for row in rows:
            place, created = DestinationPlace.objects.update_or_create(
                source_row=row["source_row"],
                defaults={
                    "destination": normalize_destination(row["destination"]),
                    "place_name": row["place_name"],
                    "rating": row["rating"],
                    "category": row["category"],
                    "review_count": row["review_count"],
                    "image_url": row["image_url"],
                },
            )
            created_count += int(created)
            updated_count += int(not created)
            imported_by_destination[place.destination] += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {len(rows)} destination places "
                f"({created_count} new, {updated_count} updated)."
            )
        )
        for destination, count in sorted(imported_by_destination.items()):
            self.stdout.write(f"{destination}: {count} places")


def read_workbook(path):
    with ZipFile(path) as archive:
        names = set(archive.namelist())
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        first_sheet = workbook.find(f"{MAIN_NS}sheets/{MAIN_NS}sheet")
        if first_sheet is None:
            raise ValueError("The workbook has no worksheets.")

        relationship_id = first_sheet.get(f"{DOC_REL_NS}id")
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        relationship = next(
            (
                item for item in relationships.findall(
                    f"{PKG_REL_NS}Relationship"
                )
                if item.get("Id") == relationship_id
            ),
            None,
        )
        if relationship is None:
            raise ValueError("Could not locate the first worksheet.")

        target = relationship.get("Target", "")
        if target.startswith("/") or "://" in target:
            raise ValueError("The first worksheet must be stored in the workbook.")
        sheet_path = posixpath.normpath(posixpath.join("xl", target))
        if not sheet_path.startswith("xl/") or sheet_path not in names:
            raise ValueError("The first worksheet path is invalid.")

        shared_strings = []
        if "xl/sharedStrings.xml" in names:
            shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared_strings = [
                "".join(node.text or "" for node in item.findall(f".//{MAIN_NS}t"))
                for item in shared_root.findall(f"{MAIN_NS}si")
            ]

        worksheet = ET.fromstring(archive.read(sheet_path))
        worksheet_rows = worksheet.findall(
            f".//{MAIN_NS}sheetData/{MAIN_NS}row"
        )

    if not worksheet_rows:
        return []

    headers = {
        column_index(cell.get("r", "")): normalize_header(cell_value(cell, shared_strings))
        for cell in worksheet_rows[0].findall(f"{MAIN_NS}c")
    }
    columns = {
        "destination": "destination",
        "places": "place_name",
        "rating": "rating",
        "type": "category",
        "review": "review_count",
        "imagelink": "image_url",
    }
    missing = {"destination", "place_name"} - set(columns.get(h, "") for h in headers.values())
    if missing:
        raise ValueError(
            "Missing required spreadsheet columns: " + ", ".join(sorted(missing))
        )

    parsed_rows = []
    for worksheet_row in worksheet_rows[1:]:
        values = {
            headers[column_index(cell.get("r", ""))]: cell_value(cell, shared_strings)
            for cell in worksheet_row.findall(f"{MAIN_NS}c")
            if column_index(cell.get("r", "")) in headers
        }
        row = {
            columns[header]: values.get(header, "")
            for header in columns
            if header in values
        }
        destination = row.get("destination", "").strip()
        place_name = re.sub(
            r"^\s*\d+\s*[.):\-]\s*",
            "",
            row.get("place_name", ""),
        ).strip()
        if not destination and not place_name:
            continue
        if not destination or not place_name:
            raise ValueError(
                f"Row {worksheet_row.get('r')} must include a destination and place name."
            )
        category = row.get("category", "").strip()
        if len(place_name) > 200 or len(category) > 200:
            raise ValueError(
                f"Row {worksheet_row.get('r')} has a place name or category that is too long."
            )
        parsed_rows.append({
            "source_row": int(worksheet_row.get("r", "0")),
            "destination": destination,
            "place_name": place_name,
            "rating": parse_rating(row.get("rating", "")),
            "category": category,
            "review_count": parse_review_count(row.get("review_count", "")),
            "image_url": parse_image_url(row.get("image_url", "")),
        })

    return parsed_rows


def cell_value(cell, shared_strings):
    if cell.get("t") == "inlineStr":
        return "".join(
            node.text or "" for node in cell.findall(f".//{MAIN_NS}t")
        )

    value = cell.find(f"{MAIN_NS}v")
    if value is None:
        return ""
    if cell.get("t") == "s":
        return shared_strings[int(value.text)]
    return value.text or ""


def column_index(reference):
    letters = "".join(character for character in reference if character.isalpha())
    index = 0
    for letter in letters.upper():
        index = index * 26 + ord(letter) - ord("A") + 1
    return index - 1


def normalize_header(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def parse_rating(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        rating = Decimal(text)
    except InvalidOperation as error:
        raise ValueError(f"Invalid place rating: {value!r}") from error
    if not rating.is_finite() or rating < 0 or rating > 5:
        raise ValueError(f"Invalid place rating: {value!r}")
    return rating


def parse_review_count(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return int(digits) if digits else None


def parse_image_url(value):
    url = str(value or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme.casefold() != "https" or not parsed.netloc:
        raise ValueError(f"Invalid image link: {url!r}")
    if len(url) > 2048:
        raise ValueError("An image link is longer than 2048 characters.")
    return url
