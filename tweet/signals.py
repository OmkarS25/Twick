from django.contrib.auth.models import User
from django.db import models
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import (
    Comment,
    Conversation,
    DirectMessage,
    Follow,
    Mention,
    Tweet,
    TweetHashtag,
    Hashtag,
    UserProfile,
)
from .utils import create_notification


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, raw=False, **kwargs):
    """Create a UserProfile when a new User is created."""
    # Fixtures load User rows with raw=True; creating profiles here would race
    # the fixture's own UserProfile rows and violate the one-to-one constraint.
    if created and not raw:
        # Use get_or_create to prevent duplicates
        UserProfile.objects.get_or_create(user=instance)


@receiver(post_save, sender=User)
def save_user_profile(sender, instance, raw=False, **kwargs):
    """Save the UserProfile when User is saved."""
    if raw:
        return
    try:
        if hasattr(instance, 'userprofile'):
            instance.userprofile.save()
        else:
            # Only create if it doesn't exist
            UserProfile.objects.get_or_create(user=instance)
    except Exception:
        # If there's any issue, silently pass to prevent crashes
        pass


# ---------------------------------------------------------------------------
# Follow graph consistency
# ---------------------------------------------------------------------------
# Twick has both a Follow row (the canonical social graph) and the legacy
# UserProfile.followers M2M used by profile/privacy checks. Mutating either one
# used to leave the other stale, which broke private-account visibility. These
# signals keep the legacy relation in sync no matter which code path (view,
# admin, shell, fixture) creates or removes a Follow row.
@receiver(post_save, sender=Follow)
def sync_follow_to_profile(sender, instance, created, raw=False, **kwargs):
    # Skip fixture loads: the fixture contains its own UserProfile rows and
    # creating one here would violate the one-to-one constraint.
    if raw:
        return
    profile, _ = UserProfile.objects.get_or_create(user=instance.following)
    profile.followers.add(instance.follower)


@receiver(post_delete, sender=Follow)
def remove_follow_from_profile(sender, instance, **kwargs):
    profile = UserProfile.objects.filter(user=instance.following).first()
    if profile:
        profile.followers.remove(instance.follower)


# ---------------------------------------------------------------------------
# Notification signals
# ---------------------------------------------------------------------------
@receiver(m2m_changed, sender=Tweet.likes.through)
def tweet_like_notification(sender, instance, action, pk_set, **kwargs):
    """Send notification when someone likes a tweet."""
    if action == 'post_add':
        for user_id in pk_set:
            if user_id != instance.user.id:  # Don't notify self
                try:
                    liker = User.objects.get(id=user_id)
                    create_notification(
                        recipient=instance.user,
                        sender=liker,
                        notification_type='like',
                        message=f"{liker.username} liked your tweet",
                        tweet=instance,
                    )
                except User.DoesNotExist:
                    pass


@receiver(m2m_changed, sender=Comment.likes.through)
def comment_like_notification(sender, instance, action, pk_set, **kwargs):
    """Send notification when someone likes a comment."""
    if action == 'post_add':
        for user_id in pk_set:
            if user_id != instance.user.id:  # Don't notify self
                try:
                    liker = User.objects.get(id=user_id)
                    create_notification(
                        recipient=instance.user,
                        sender=liker,
                        notification_type='like',
                        message=f"{liker.username} liked your comment",
                        comment=instance,
                    )
                except User.DoesNotExist:
                    pass


@receiver(post_save, sender=Comment)
def comment_notification(sender, instance, created, raw=False, **kwargs):
    """Send notification when someone comments on a tweet."""
    if created and not raw:
        # Don't notify if user is commenting on their own tweet
        if instance.user != instance.tweet.user:
            create_notification(
                recipient=instance.tweet.user,
                sender=instance.user,
                notification_type='comment',
                message=f"{instance.user.username} commented on your tweet",
                tweet=instance.tweet,
                comment=instance,
            )


@receiver(post_save, sender=Tweet)
def reply_notification(sender, instance, created, raw=False, **kwargs):
    """Send notification when someone replies to a tweet."""
    if created and not raw and instance.parent_tweet:
        # Don't notify if user is replying to their own tweet
        if instance.user != instance.parent_tweet.user:
            create_notification(
                recipient=instance.parent_tweet.user,
                sender=instance.user,
                notification_type='reply',
                message=f"{instance.user.username} replied to your tweet",
                tweet=instance.parent_tweet,
            )


@receiver(post_save, sender=Mention)
def mention_notification(sender, instance, created, raw=False, **kwargs):
    """Send notification when a tweet mentions another user."""
    if created and not raw and instance.mentioned_user != instance.tweet.user:
        create_notification(
            recipient=instance.mentioned_user,
            sender=instance.tweet.user,
            notification_type='mention',
            message=f"{instance.tweet.user.username} mentioned you in a tweet",
            tweet=instance.tweet,
        )


# ---------------------------------------------------------------------------
# Hashtag counters
# ---------------------------------------------------------------------------
@receiver(post_delete, sender=TweetHashtag)
def decrement_hashtag_count(sender, instance, **kwargs):
    """Keep Hashtag.tweet_count correct when a tweet or relation is deleted."""
    Hashtag.objects.filter(pk=instance.hashtag_id, tweet_count__gt=0).update(
        tweet_count=models.F('tweet_count') - 1
    )


# ---------------------------------------------------------------------------
# Uploaded media cleanup
# ---------------------------------------------------------------------------
# Deleting a model row does not delete its file from local disk or RustFS.
# Without this, replacing an avatar or deleting a tweet leaves paid-for object
# storage forever. The storage backend's delete() works for both local files
# and S3-compatible buckets.
MEDIA_FIELDS = {
    Tweet: ('image',),
    UserProfile: ('avatar', 'cover_photo'),
    Conversation: ('group_avatar',),
    DirectMessage: ('image', 'video', 'audio', 'file'),
}


@receiver(pre_save)
def delete_replaced_media(sender, instance, **kwargs):
    fields = MEDIA_FIELDS.get(sender)
    if not fields or not instance.pk:
        return

    try:
        previous = sender.objects.get(pk=instance.pk)
    except sender.DoesNotExist:
        return

    for field_name in fields:
        old_file = getattr(previous, field_name)
        new_file = getattr(instance, field_name)
        if old_file and old_file.name and (
            not new_file or new_file.name != old_file.name
        ):
            old_file.delete(save=False)


@receiver(post_delete)
def delete_media_on_delete(sender, instance, **kwargs):
    fields = MEDIA_FIELDS.get(sender)
    if not fields:
        return

    for field_name in fields:
        file_field = getattr(instance, field_name)
        if file_field and file_field.name:
            file_field.delete(save=False)
