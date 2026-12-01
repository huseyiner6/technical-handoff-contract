import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create a consistent SQLite backup at a new local file path."

    def add_arguments(self, parser):
        parser.add_argument("destination", type=Path)

    def handle(self, destination, **options):
        source = Path(settings.DATABASES["default"]["NAME"]).resolve()
        destination = destination.resolve()
        if not source.is_file() or not destination.parent.is_dir():
            raise CommandError("Initialize the database and create the destination folder first.")
        try:
            with tempfile.NamedTemporaryFile(dir=destination.parent) as tmp:
                with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as live:
                    with closing(sqlite3.connect(tmp.name)) as backup:
                        live.backup(backup)
                        if backup.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                            raise CommandError("The backup did not pass the SQLite integrity check.")
                        if not backup.execute("SELECT 1 FROM sqlite_master WHERE name='handoff_workspace'").fetchone():
                            raise CommandError("The source is missing the handoff schema.")
                os.link(tmp.name, destination)
        except FileExistsError as exc:
            raise CommandError("Choose a new destination file. This path already exists.") from exc
        self.stdout.write(self.style.SUCCESS(f"Backup created at {destination}."))
