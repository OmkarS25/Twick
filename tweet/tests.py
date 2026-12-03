import json
import shutil
import tempfile

from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings

from .forms import DirectMessageForm, ReplyForm
from .models import (
    Conversation,
    DirectMessage,
    Follow,
    FollowRequest,
    Hashtag,
    Notification,
    Tweet,
    UserProfile,
)


class FollowGraphTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user('alice', password='pass12345')
        self.bob = User.objects.create_user('bob', password='pass12345')

    def test_follow_row_updates_legacy_profile_relation(self):
        Follow.objects.create(follower=self.alice, following=self.bob)

        self.assertIn(self.alice, self.bob.userprofile.followers.all())

        Follow.objects.filter(follower=self.alice, following=self.bob).delete()
        self.assertNotIn(self.alice, self.bob.userprofile.followers.all())

    def test_private_tweet_visible_to_follower_only(self):
        Follow.objects.create(follower=self.alice, following=self.bob)
        tweet = Tweet.objects.create(user=self.bob, text='secret', privacy='private')

        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(f'/tweet/{tweet.id}/').status_code, 200)

        self.client.force_login(User.objects.create_user('carol', password='pass12345'))
        self.assertEqual(self.client.get(f'/tweet/{tweet.id}/').status_code, 302)


class ConversationTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user('alice', password='pass12345')
        self.bob = User.objects.create_user('bob', password='pass12345')
        self.conversation = Conversation.objects.create()
        self.conversation.participants.add(self.alice, self.bob)

    def test_unread_count_uses_read_by_relation(self):
        message = DirectMessage.objects.create(
            conversation=self.conversation,
            sender=self.alice,
            content='hello',
        )

        self.assertEqual(self.conversation.get_unread_count(self.bob), 1)
        message.mark_as_read(self.bob)
        self.assertEqual(self.conversation.get_unread_count(self.bob), 0)
        self.assertEqual(self.conversation.get_unread_count(self.alice), 0)


class HashtagTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user('alice', password='pass12345')

    def test_duplicate_hashtags_count_once_and_delete_decrements(self):
        tweet = Tweet.objects.create(
            user=self.alice,
            text='#Same #same #other',
        )

        self.assertEqual(Hashtag.objects.get(name='same').tweet_count, 1)
        self.assertEqual(Hashtag.objects.get(name='other').tweet_count, 1)

        tweet.delete()
        self.assertEqual(Hashtag.objects.get(name='same').tweet_count, 0)
        self.assertEqual(Hashtag.objects.get(name='other').tweet_count, 0)

    def test_editing_text_removes_old_hashtags(self):
        tweet = Tweet.objects.create(user=self.alice, text='#old')
        tweet.text = '#new'
        tweet.save()

        self.assertEqual(Hashtag.objects.get(name='old').tweet_count, 0)
        self.assertEqual(Hashtag.objects.get(name='new').tweet_count, 1)


class FormValidationTests(TestCase):
    def test_quicktime_video_is_accepted(self):
        form = DirectMessageForm(
            data={'content': ''},
            files={
                'video': SimpleUploadedFile(
                    'clip.mov', b'not-really-a-video', content_type='video/quicktime'
                )
            },
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_reply_rejects_large_image(self):
        image = SimpleUploadedFile(
            'big.png', b'x' * (5 * 1024 * 1024 + 1), content_type='image/png'
        )
        form = ReplyForm(data={'text': 'reply'}, files={'image': image})

        self.assertFalse(form.is_valid())
        self.assertIn('image', form.errors)


class NotificationActionTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user('alice', password='pass12345')
        self.bob = User.objects.create_user('bob', password='pass12345')

    def test_follow_request_notification_can_be_accepted(self):
        request = FollowRequest.objects.create(
            from_user=self.alice, to_user=self.bob, status='pending'
        )
        notification = Notification.objects.create(
            recipient=self.bob,
            sender=self.alice,
            notification_type='follow_request',
            message='alice requested to follow you',
        )
        self.client.force_login(self.bob)

        response = self.client.post(
            f'/api/notifications/{notification.id}/follow-request/',
            data=json.dumps({'action': 'accept'}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 200)
        request.refresh_from_db()
        self.assertEqual(request.status, 'accepted')
        self.assertTrue(
            Follow.objects.filter(follower=self.alice, following=self.bob).exists()
        )
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)


class PageRenderTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user('alice', password='pass12345')
        self.bob = User.objects.create_user('bob', password='pass12345')

    def test_secondary_pages_render(self):
        self.client.force_login(self.alice)

        for url in (
            '/search/advanced/',
            '/blocked-users/',
            '/muted-users/',
            '/profile/alice/followers/',
            '/profile/alice/following/',
            '/notifications/',
            '/messages/',
            '/messages/start/',
            '/accounts/password_change/',
            '/accounts/password_change/done/',
            '/accounts/password_reset/',
            '/accounts/password_reset/done/',
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)


class SeedCommandTests(TestCase):
    def test_demo_seed_is_idempotent(self):
        call_command('seed_demo_data', '--skip-media', verbosity=0)
        first_counts = (
            User.objects.count(),
            Tweet.objects.count(),
            UserProfile.objects.count(),
        )

        call_command('seed_demo_data', '--skip-media', verbosity=0)
        second_counts = (
            User.objects.count(),
            Tweet.objects.count(),
            UserProfile.objects.count(),
        )

        self.assertEqual(first_counts, second_counts)
        self.assertEqual(first_counts[0], 7)
        self.assertEqual(first_counts[1], 10)
        self.assertEqual(first_counts[2], 7)
        self.assertIsNotNone(authenticate(username='demo', password='twickdemo'))


class MediaCleanupTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user('alice', password='pass12345')
        self.temp_media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_media, True)

    def test_deleting_tweet_deletes_uploaded_file(self):
        image = SimpleUploadedFile('tiny.png', _png_bytes(), content_type='image/png')

        with override_settings(MEDIA_ROOT=self.temp_media):
            tweet = Tweet.objects.create(user=self.alice, text='image', image=image)
            storage = tweet.image.storage
            name = tweet.image.name
            self.assertTrue(storage.exists(name))

            tweet.delete()

            self.assertFalse(storage.exists(name))


def _png_bytes():
    # 1x1 transparent PNG.
    return (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
        b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
        b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
    )
