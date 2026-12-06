"""
Load every state, district (as a city) and pincode of India from the official
India Post "All India Pincode Directory" (data.gov.in). Safe to run many times:
only missing rows are added; nothing you already have is changed or deleted.

Two ways to get the data:

  A) Download the CSV yourself (free sign-up on data.gov.in), then:
        python manage.py load_pincodes --file "C:\\Downloads\\pincode_directory.csv"
     (several --file values are fine, e.g. one file per state)

  B) Let the command download it with your free data.gov.in API key:
        set DATA_GOV_IN_API_KEY in .env (or pass --api-key), then
        python manage.py load_pincodes --fetch
     Add --save pincodes.csv to keep a copy for next time.

Add --dry-run to only count what would be added.
"""
import csv
import os

from django.core.management.base import BaseCommand, CommandError

from locations import india_post


class Command(BaseCommand):
    help = "Load all states, districts (cities) and pincodes from the India Post directory."

    def add_arguments(self, parser):
        parser.add_argument("--file", action="append", default=[], help="Directory CSV downloaded from data.gov.in.")
        parser.add_argument("--fetch", action="store_true", help="Download with the data.gov.in API.")
        parser.add_argument("--api-key", default="", help="data.gov.in API key (default: DATA_GOV_IN_API_KEY).")
        parser.add_argument("--resource-id", default=india_post.DEFAULT_RESOURCE_ID)
        parser.add_argument("--save", default="", help="With --fetch: also save the downloaded rows to this CSV.")
        parser.add_argument("--dry-run", action="store_true", help="Only count, save nothing.")

    def handle(self, *args, **options):
        rows = []
        for path in options["file"]:
            if not os.path.exists(path):
                raise CommandError(f"File not found: {path}")
            file_rows = india_post.read_file(path)
            self.stdout.write(f"{path}: {len(file_rows)} rows")
            rows.extend(file_rows)

        if options["fetch"]:
            api_key = options["api_key"] or os.getenv("DATA_GOV_IN_API_KEY", "")
            if not api_key:
                raise CommandError("Set DATA_GOV_IN_API_KEY in .env or pass --api-key (free key on data.gov.in).")
            self.stdout.write("Downloading from data.gov.in (a few minutes)...")
            fetched = india_post.fetch_rows(api_key, options["resource_id"], log=self.stdout.write)
            if options["save"] and fetched:
                with open(options["save"], "w", newline="", encoding="utf-8-sig") as handle:
                    writer = csv.DictWriter(handle, fieldnames=list(fetched[0].keys()), extrasaction="ignore")
                    writer.writeheader()
                    writer.writerows(fetched)
                self.stdout.write(f"Saved a copy to {options['save']}")
            rows.extend(fetched)

        if not rows:
            raise CommandError("No data. Use --file <csv> or --fetch (see: python manage.py help load_pincodes).")

        summary = india_post.import_rows(rows, dry_run=options["dry_run"])
        prefix = "DRY RUN - nothing saved. Would add" if summary["dry_run"] else "Added"
        self.stdout.write(self.style.SUCCESS(
            f"{prefix}: {summary['cities_created']} cities (districts), {summary['pincodes_created']} pincodes. "
            f"Already there: {summary['pincodes_existing']} pincodes. Rows read: {summary['rows']}."
        ))
        skipped = (summary["skipped_bad_pincode"] + summary["skipped_unknown_state"]
                   + summary["skipped_missing_district"])
        if skipped:
            self.stdout.write(self.style.WARNING(
                f"Skipped {skipped} rows: bad pincode {summary['skipped_bad_pincode']}, "
                f"no district {summary['skipped_missing_district']}, "
                f"unknown state {summary['skipped_unknown_state']} {summary['unknown_states'][:10]}"
            ))
