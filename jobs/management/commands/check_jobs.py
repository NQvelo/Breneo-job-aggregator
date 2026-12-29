"""Compatibility entry point. Never bypass the primary import filters."""
from .fetch_jobs import Command as FetchCommand


class Command(FetchCommand):
    help = "Run the same verified imports as fetch_jobs."
