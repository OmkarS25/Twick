"""Seed the demo database from the committed fixture and bundled media.

The fixture is a normal Django ``dumpdata`` export of the project's showcase
data. Loading it is idempotent: rows with fixed primary keys are updated,
users are matched by username (natural key), and the media sync skips objects
that already exist in the configured storage backend.

This command is safe to run on every container start, which is exactly what an
ephemeral deployment platform such as Vercel needs.
"""

import json
import os
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.models import Count
from django.db.models.signals import m2m_changed

from tweet import signals as tweet_signals
from tweet.models import Comment, Follow, Hashtag, Tweet, UserProfile

FIXTURE_NAME = "demo_data"
SEED_LOCK_ID = 0x545749434B  # "TWICK"
DEFAULT_DEMO_PASSWORD = "twickdemo"


class Command(BaseCommand):
    help = "Load the committed demo fixture, repair derived data, and upload demo media."

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-media",
            action="store_true",
            help="Do not copy/upload files from demo_media/.",
        )
        parser.add_argument(
            "--reset-passwords",
            action="store_true",
            help="Reset fixture users' passwords to DEMO_USER_PASSWORD.",
        )

    def handle(self, *args, **options):
        locked = self._acquire_lock()
        if locked is False:
            self.stdout.write("Another instance is seeding demo data; skipping.")
            return

        try:
            self.stdout.write("Loading demo fixture...")
            self._load_fixture()

            self._ensure_profiles()
            self._repair_social_graph()
            self._repair_hashtags_and_mentions()
            self._maybe_reset_passwords(options["reset_passwords"])
            self._ensure_demo_admin()

            if not options["skip_media"]:
                self._sync_media()

            self.stdout.write(self.style.SUCCESS("Demo data is ready."))
        finally:
            self._release_lock(locked)

    # ------------------------------------------------------------------
    # Locking
    # ------------------------------------------------------------------
    def _acquire_lock(self):
        """Avoid concurrent cold starts racing to load the same fixture."""
        if connection.vendor != "postgresql":
            return True

        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [SEED_LOCK_ID])
            return bool(cursor.fetchone()[0])

    def _release_lock(self, locked):
        if locked and connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [SEED_LOCK_ID])

    # ------------------------------------------------------------------
    # Fixture loading
    # ------------------------------------------------------------------
    def _load_fixture(self):
        """Load the fixture without generating notifications for fixture likes."""
        like_senders = (
            (tweet_signals.tweet_like_notification, Tweet.likes.through),
            (tweet_signals.comment_like_notification, Comment.likes.through),
        )
        for receiver, sender in like_senders:
            m2m_changed.disconnect(receiver, sender=sender)

        try:
            call_command("loaddata", FIXTURE_NAME, verbosity=0)
        finally:
            for receiver, sender in like_senders:
                m2m_changed.connect(receiver, sender=sender)

    # ------------------------------------------------------------------
    # Data repairs
    # ------------------------------------------------------------------
    def _ensure_profiles(self):
        User = get_user_model()
        for user in User.objects.all().iterator():
            UserProfile.objects.get_or_create(user=user)

    def _repair_social_graph(self):
        # The fixture was produced from a database that used both the Follow
        # table and the legacy UserProfile.followers M2M. Make them agree in
        # both directions, just like migration 0007 does.
        for follow in Follow.objects.all().iterator():
            profile, _ = UserProfile.objects.get_or_create(user_id=follow.following_id)
            profile.followers.add(follow.follower_id)

        for profile in UserProfile.objects.all().iterator():
            for follower_id in profile.followers.values_list("id", flat=True):
                Follow.objects.get_or_create(
                    follower_id=follower_id,
                    following_id=profile.user_id,
                )

    def _repair_hashtags_and_mentions(self):
        # Older application versions could leave hashtag counters/relations
        # stale. Rebuild relations from tweet text, then recompute counters.
        for tweet in Tweet.objects.all().iterator():
            tweet._sync_hashtags()
            tweet._sync_mentions()

        for hashtag in Hashtag.objects.annotate(relation_count=Count("tweet_relations")):
            if hashtag.tweet_count != hashtag.relation_count:
                Hashtag.objects.filter(pk=hashtag.pk).update(
                    tweet_count=hashtag.relation_count
                )

    def _fixture_usernames(self):
        fixture = Path(settings.BASE_DIR) / "tweet" / "fixtures" / f"{FIXTURE_NAME}.json"
        if not fixture.exists():
            return set()

        with fixture.open(encoding="utf-8") as handle:
            payload = json.load(handle)

        return {
            entry["fields"]["username"]
            for entry in payload
            if entry.get("model") == "auth.user" and "username" in entry.get("fields", {})
        }

    def _maybe_reset_passwords(self, force=False):
        if not force and os.environ.get("DEMO_RESET_PASSWORDS", "0") != "1":
            return

        User = get_user_model()
        password = os.environ.get("DEMO_USER_PASSWORD", DEFAULT_DEMO_PASSWORD)
        updated = 0
        for user in User.objects.filter(username__in=self._fixture_usernames()):
            user.set_password(password)
            user.save(update_fields=["password"])
            updated += 1

        if updated:
            self.stdout.write(f"Reset passwords for {updated} demo users.")

    def _ensure_demo_admin(self):
        if os.environ.get("DEMO_ADMIN_ENABLED", "1") != "1":
            return

        User = get_user_model()
        username = os.environ.get("DEMO_ADMIN_USERNAME", "demo")
        password = os.environ.get(
            "DEMO_ADMIN_PASSWORD",
            os.environ.get("DEMO_USER_PASSWORD", DEFAULT_DEMO_PASSWORD),
        )
        email = os.environ.get("DEMO_ADMIN_EMAIL", "demo@twick.local")

        user, _ = User.objects.get_or_create(
            username=username,
            defaults={
                "email": email,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        user.email = email
        user.is_staff = True
        user.is_superuser = True
        user.set_password(password)
        user.save()
        UserProfile.objects.get_or_create(user=user)

    # ------------------------------------------------------------------
    # Media
    # ------------------------------------------------------------------
    def _sync_media(self):
        source_root = Path(settings.BASE_DIR) / "demo_media"
        if not source_root.exists():
            return

        uploaded = 0
        for source in sorted(source_root.rglob("*")):
            if not source.is_file():
                continue

            relative_path = source.relative_to(source_root).as_posix()
            if default_storage.exists(relative_path):
                continue

            with source.open("rb") as handle:
                default_storage.save(relative_path, File(handle))
            uploaded += 1

        if uploaded:
            self.stdout.write(f"Uploaded {uploaded} demo media file(s).")
