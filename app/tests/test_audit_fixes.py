import importlib
import io
import os
import time
from datetime import datetime
from unittest import mock

import requests
from PIL import Image
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import SuspiciousFileOperation, ValidationError
from django.contrib.gis.geos import Polygon
from guardian.shortcuts import assign_perm
from rest_framework import status
from rest_framework.test import APIClient

import worker.tasks
from app import cogeo, pending_actions
from app.models import Project, Task
from app.models.task import validate_task_options
from app.plugins.functions import enable_plugin
from app.security import path_traversal_check, check_import_url, get_import_stream
from nodeodm import status_codes
from nodeodm.models import ProcessingNode
from webodm import settings
from .classes import BootTransactionTestCase
from .utils import clear_test_media_root


class TestAuditFixes(BootTransactionTestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.get(username="testuser")
        self.other_user = User.objects.get(username="testuser2")
        self.project = Project.objects.get(owner=self.user)
        self.client = APIClient()
        self.client.login(username="testuser", password="test1234")

    def tearDown(self):
        clear_test_media_root()

    def test_task_lock(self):
        redis_client = worker.tasks.redis_client
        lock_id = 'task_lock_test'
        redis_client.delete(lock_id)

        self.assertTrue(worker.tasks.acquire_task_lock(lock_id, 'a'))
        self.assertTrue(0 < redis_client.ttl(lock_id) <= worker.tasks.TASK_LOCK_TIMEOUT)

        # Attempts to lock do not extend the lock of a worker that is gone
        redis_client.expire(lock_id, 1)
        self.assertFalse(worker.tasks.acquire_task_lock(lock_id, 'b'))
        worker.tasks.refresh_task_lock(lock_id, 'b')
        worker.tasks.release_task_lock(lock_id, 'b')
        self.assertTrue(redis_client.exists(lock_id))
        time.sleep(1.2)
        self.assertTrue(worker.tasks.acquire_task_lock(lock_id, 'b'))

        # The owner can refresh and release
        redis_client.expire(lock_id, 1)
        worker.tasks.refresh_task_lock(lock_id, 'b')
        self.assertTrue(redis_client.ttl(lock_id) > 1)
        worker.tasks.release_task_lock(lock_id, 'b')
        self.assertFalse(redis_client.exists(lock_id))

        # Locks from previous versions had no expiration
        redis_client.set(lock_id, time.time())
        self.assertFalse(worker.tasks.acquire_task_lock(lock_id, 'a'))
        self.assertTrue(redis_client.ttl(lock_id) > 0)
        redis_client.delete(lock_id)

    def test_process_task_releases_lock(self):
        task = Task.objects.create(project=self.project)
        lock_id = 'task_lock_{}'.format(task.id)

        def process(task):
            self.assertTrue(worker.tasks.redis_client.exists(lock_id))
        with mock.patch.object(Task, 'process', autospec=True, side_effect=process) as m:
            worker.tasks.process_task(str(task.id))
            self.assertEqual(m.call_count, 1)
            self.assertFalse(worker.tasks.redis_client.exists(lock_id))

    def test_duplicate(self):
        node = ProcessingNode.objects.create(hostname="invalid.localhost", port=11224)
        task = Task.objects.create(project=self.project, name="Test", uuid="job", processing_node=node, public=True,
                                   status=status_codes.RUNNING, pending_action=pending_actions.REMOVE, running_progress=0.5)
        os.makedirs(task.task_path(), exist_ok=True)
        with open(task.task_path("a.jpg"), "w") as f:
            f.write("image")
        task.console += "original\n"

        copy = task.duplicate()
        self.assertEqual(copy.uuid, "")
        self.assertFalse(copy.public)
        self.assertTrue(copy.status is None)
        self.assertTrue(copy.pending_action is None)
        self.assertEqual(copy.running_progress, 0)

        # Images are shared, files that change are not
        self.assertTrue(os.path.samefile(task.task_path("a.jpg"), copy.task_path("a.jpg")))
        copy.console += "copy\n"
        self.assertEqual(Task.objects.get(pk=task.id).console.output(), "original\n")

        copy.pending_action = pending_actions.REMOVE
        copy.status = status_codes.COMPLETED
        copy.save()
        with mock.patch.object(ProcessingNode, 'remove_task') as m:
            copy.process()
            self.assertFalse(m.called)

        # Results are kept
        Task.objects.filter(pk=task.id).update(status=status_codes.COMPLETED, pending_action=None)
        self.assertEqual(Task.objects.get(pk=task.id).duplicate().status, status_codes.COMPLETED)

    def test_quota_notification_failure(self):
        self.user.profile.quota = 0
        self.user.profile.save()
        self.user.profile.clear_quota_deadline()
        Task.objects.create(project=self.project, size=10)
        with mock.patch.object(worker.tasks.settings, 'QUOTA_EXCEEDED_NOTIFY_URL', 'http://example.com'), \
             mock.patch('worker.tasks.time.sleep'), \
             mock.patch('worker.tasks.requests.post', side_effect=requests.exceptions.ConnectionError("offline")) as m:
            worker.tasks.check_quotas()
            self.assertEqual(m.call_count, 10)
        self.user.profile.clear_quota_deadline()

    def test_task_options(self):
        validate_task_options([{'name': 'a', 'value': 0}, {'name': 'b', 'value': False}, {'name': 'c', 'value': 'x'}])
        for invalid in [None, '']:
            self.assertRaises(ValidationError, validate_task_options, [{'name': 'a', 'value': invalid}])
        self.assertRaises(ValidationError, validate_task_options, [{'name': 'a'}])

    def test_gdal_version(self):
        with mock.patch('app.cogeo.shutil.which', return_value='gdal_translate'), \
             mock.patch('app.cogeo.subprocess.check_output', return_value=b'GDAL 3.10.12, released 2025/01/01'):
            self.assertEqual(cogeo.get_gdal_version(), (3, 10, 12))

    def test_path_traversal(self):
        self.assertEqual(path_traversal_check("/a/b/c", "/a/b"), "/a/b/c")
        for path in ["/a/bc", "/a/b/../c", "/a"]:
            self.assertRaises(SuspiciousFileOperation, path_traversal_check, path, "/a/b")

    def test_metadata(self):
        crop = Polygon(((0, 0), (0, 1), (1, 1), (0, 0)))
        task = Task.objects.create(project=self.project, public=True, crop=crop, orthophoto_extent=crop)
        url = "/api/projects/{}/tasks/{}/orthophoto/metadata".format(self.project.id, task.id)
        self.assertEqual(self.client.get(url + "?boundaries=invalid").status_code, status.HTTP_400_BAD_REQUEST)

        with mock.patch('app.api.tiler.os.path.isfile', return_value=True), \
             mock.patch('app.api.tiler.COGReader', side_effect=IndexError("test")):
            self.assertEqual(APIClient().get(url).status_code, status.HTTP_400_BAD_REQUEST)
            task.refresh_from_db()
            self.assertFalse(task.crop is None)

            self.assertEqual(self.client.get(url).status_code, status.HTTP_400_BAD_REQUEST)
            task.refresh_from_db()
            self.assertTrue(task.crop is None)

    def test_public_task_limits(self):
        task = Task.objects.create(project=self.project, public=True)
        url = "/api/projects/{}/tasks/{}/".format(self.project.id, task.id)
        anonymous = APIClient()

        self.assertEqual(anonymous.get(url + "orthophoto/tiles/1/1/1@50x.png").status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(anonymous.get(url + "orthophoto/tiles/1/1/1@2x.png").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(anonymous.get(url + "backup").status_code, status.HTTP_404_NOT_FOUND)

        cache.delete('throttle_anon_jobs_10.0.0.1')
        with mock.patch.object(settings, 'ANONYMOUS_JOBS_RATE', '2/hour'):
            def export(client):
                return client.post(url + "orthophoto/export", REMOTE_ADDR='10.0.0.1').status_code
            self.assertEqual([export(anonymous) for _ in range(3)], [404, 404, 429])
            self.assertEqual([export(self.client) for _ in range(3)], [404, 404, 404])
        cache.delete('throttle_anon_jobs_10.0.0.1')

    def test_emails_are_private(self):
        def users(query=""):
            return {u['username']: u['email'] for u in self.client.get("/api/users/" + query).data}

        self.assertEqual(users()['testuser2'], '')
        self.assertEqual(users()['testuser'], 'user@test.com')
        self.assertEqual(users("?search=user2@"), {})
        self.assertTrue('testuser2' in users("?search=user2@test.com"))

        self.client.login(username="testsuperuser", password="test1234")
        self.assertEqual(users("?search=user2@"), {'testuser2': 'user2@test.com'})

    def test_processing_node_access(self):
        node = ProcessingNode.objects.create(hostname="invalid.localhost", port=11224, token="secret")
        page, api = "/processingnode/{}/".format(node.id), "/api/processingnodes/{}/".format(node.id)
        self.assertEqual(self.client.get(page).status_code, status.HTTP_404_NOT_FOUND)

        assign_perm('view_processingnode', self.user, node)
        self.assertEqual(self.client.get(page).status_code, status.HTTP_200_OK)
        self.assertFalse('token' in self.client.get(api).data)

        self.client.login(username="testsuperuser", password="test1234")
        self.assertEqual(self.client.get(api).data['token'], "secret")

    def test_login_limit(self):
        def login(password):
            return APIClient().post('/api/token-auth/', {'username': 'testuser2', 'password': password}).status_code
        def web_login(password, ip):
            return APIClient().post('/login/', {'username': 'testuser2', 'password': password}, HTTP_X_REAL_IP=ip).status_code

        cache.clear()
        try:
            # A successful login clears the count
            for _ in range(settings.LOGIN_MAX_FAILURES - 1):
                self.assertEqual(web_login('wrong', '10.0.0.1'), status.HTTP_200_OK)
            self.assertEqual(web_login('test1234', '10.0.0.1'), status.HTTP_302_FOUND)

            for _ in range(settings.LOGIN_MAX_FAILURES):
                web_login('wrong', '10.0.0.1')
            self.assertEqual(web_login('test1234', '10.0.0.1'), status.HTTP_200_OK)
            self.assertEqual(web_login('test1234', '10.0.0.2'), status.HTTP_302_FOUND)

            for _ in range(settings.LOGIN_MAX_FAILURES):
                login('wrong')
            self.assertEqual(login('test1234'), status.HTTP_400_BAD_REQUEST)
        finally:
            cache.clear()

    def test_project_charts(self):
        enable_plugin('projects-charts')
        year = datetime.now().year
        Project.objects.all().update(created_at="{}-01-15T00:00:00Z".format(year))
        Project.objects.filter(owner=self.user).update(created_at="{}-03-15T00:00:00Z".format(year))
        count = Project.objects.count()
        res = self.client.get("/plugins/projects-charts/?year={}".format(year))
        self.assertEqual(res.context['projects_by_month'], [count - 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0])

    def test_removed_notification(self):
        enable_plugin('tasknotification')
        from coreplugins.tasknotification import signals
        task = Task.objects.create(project=self.project, name="Removed")
        with mock.patch.object(signals.config, 'load', return_value={'notify_task_removed': True, 'notification_app_name': ''}), \
             mock.patch.object(signals.notification, 'send') as m:
            task.delete()
            self.assertEqual(m.call_count, 1)
            self.assertTrue("Removed" in m.call_args[0][1])

    def test_public_task_images(self):
        task = Task.objects.create(project=self.project, public=True)
        os.makedirs(task.task_path(), exist_ok=True)
        Image.new('RGB', (4000, 10)).save(task.task_path("a.jpg"))
        url = "/api/projects/{}/tasks/{}/images/".format(self.project.id, task.id)

        def width(client):
            res = client.get(url + "thumbnail/a.jpg?size=999999")
            return Image.open(io.BytesIO(res.content)).size[0]

        self.assertEqual(APIClient().get(url + "download/a.jpg").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(width(APIClient()), 1920)
        self.assertEqual(self.client.get(url + "download/a.jpg").status_code, status.HTTP_200_OK)
        self.assertEqual(width(self.client), 4000)

    def test_import_url(self):
        for url in ["http://169.254.169.254/latest", "http://[fe80::1]/", "http://[::ffff:169.254.169.254]/", "http://0.0.0.0/", "ftp://127.0.0.1/", "http://"]:
            self.assertRaises(SuspiciousFileOperation, check_import_url, url)
        for url in ["http://127.0.0.1:8000/all.zip", "http://192.168.1.2/all.zip", "https://10.0.0.1/"]:
            check_import_url(url)

        # Redirects are checked too
        redirect = mock.Mock(is_redirect=True, headers={'location': 'http://169.254.169.254/'})
        with mock.patch('app.security.requests.get', return_value=redirect) as m:
            self.assertRaises(SuspiciousFileOperation, get_import_stream, "http://127.0.0.1/")
            self.assertEqual(m.call_count, 1)
        redirect.headers = {'location': '/again'}
        with mock.patch('app.security.requests.get', return_value=redirect):
            self.assertRaises(requests.exceptions.TooManyRedirects, get_import_stream, "http://127.0.0.1/")

    def test_align_service_epsg(self):
        process = importlib.import_module('coreplugins.align-service.process')
        config = {'service_url': 'http://localhost/?', 'coverage_id': 'c', 'token': 't', 'buffer_size': 0, 'epsg': 32740}
        task = mock.Mock()
        # Mauritius, UTM zone 40S
        coords = [[57.50, -20.20], [57.51, -20.20], [57.51, -20.21]]
        with mock.patch.object(process, 'config', return_value=config), \
             mock.patch.object(process.requests, 'get', return_value=mock.Mock(status_code=404)) as m:
            process.generate_align_tif(coords, task)
            url = m.call_args[0][0]
            east = float(url.split("subset=E(")[1].split(",")[0])
            north = float(url.split("subset=N(")[1].split(",")[0])
            self.assertTrue(552000 < east < 552500)
            self.assertTrue(7765000 < north < 7766500)
