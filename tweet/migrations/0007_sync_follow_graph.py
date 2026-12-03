from django.db import migrations


def sync_follow_graph(apps, schema_editor):
    """Make Follow rows and UserProfile.followers agree on existing data.

    Before this fix the "enhanced" follow view only wrote Follow rows while the
    profile view wrote only the legacy M2M, so a live database can contain one
    side without the other. Backfill in both directions once.
    """
    Follow = apps.get_model('tweet', 'Follow')
    UserProfile = apps.get_model('tweet', 'UserProfile')

    for follow in Follow.objects.all().iterator():
        profile, _ = UserProfile.objects.get_or_create(user_id=follow.following_id)
        profile.followers.add(follow.follower_id)

    for profile in UserProfile.objects.all().iterator():
        for follower_id in profile.followers.values_list('id', flat=True):
            Follow.objects.get_or_create(
                follower_id=follower_id,
                following_id=profile.user_id,
            )


class Migration(migrations.Migration):

    dependencies = [
        ('tweet', '0006_hashtag_popularsearch_conversation_directmessage_and_more'),
    ]

    operations = [
        migrations.RunPython(sync_follow_graph, migrations.RunPython.noop),
    ]
