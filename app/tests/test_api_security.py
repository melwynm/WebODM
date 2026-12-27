import os
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from guardian.shortcuts import assign_perm
from rest_framework import status
from rest_framework.test import APIClient

from app.models import Preset, Project, Task
from app.plugins.functions import enable_plugin, get_plugin_by_name
from nodeodm.models import ProcessingNode
from webodm import settings
from .classes import BootTransactionTestCase
from .utils import clear_test_media_root


class TestApiSecurity(BootTransactionTestCase):
    def setUp(self):
        super().setUp()

        patcher = mock.patch('app.api.tasks.worker_tasks.process_task')
        patcher.start()
        self.addCleanup(patcher.stop)

        self.user = User.objects.get(username="testuser")
        self.other_user = User.objects.get(username="testuser2")
        self.project = Project.objects.get(owner=self.user)
        self.other_project = Project.objects.get(owner=self.other_user)
        self.task = Task.objects.create(project=self.project, name="Test")
        self.upload_url = "/api/projects/{}/tasks/{}/upload/".format(self.project.id, self.task.id)

        self.client = APIClient()
        self.client.login(username="testuser", password="test1234")

    def tearDown(self):
        clear_test_media_root()

    def upload_chunk(self, index, offset, data, total=3, uuid='abc-security-test'):
        return self.client.post(self.upload_url, {
            'images': SimpleUploadedFile('a.jpg', data),
            'dzuuid': uuid,
            'dzchunkindex': index,
            'dztotalchunkcount': total,
            'dzchunkbyteoffset': offset
        })

    def test_cannot_assign_others_project(self):
        tasks_url = "/api/projects/{}/tasks/".format(self.project.id)
        res = self.client.post(tasks_url, {'partial': True, 'name': 'moved', 'project': self.other_project.id}, format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Task.objects.filter(name='moved').exists())

        res = self.client.post(self.upload_url, {'images': SimpleUploadedFile('a.jpg', b'x'), 'project': self.other_project.id})
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.task.refresh_from_db()
        self.assertEqual(self.task.project, self.project)

        for invalid in ['', 'abc', None]:
            res = self.client.patch("{}{}/".format(tasks_url, self.task.id), {'project': invalid}, format='json')
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # Own project is fine
        res = self.client.post(tasks_url, {'partial': True, 'name': 'own', 'project': self.project.id}, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

    def test_cannot_assign_others_node(self):
        node = ProcessingNode.objects.create(hostname="invalid.localhost", port=11224)
        tasks_url = "/api/projects/{}/tasks/".format(self.project.id)
        task_url = "{}{}/".format(tasks_url, self.task.id)

        res = self.client.post(tasks_url, {'partial': True, 'processing_node': node.id}, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        res = self.client.patch(task_url, {'processing_node': node.id}, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Tasks in shared projects can keep a node that the user cannot see
        Task.objects.filter(pk=self.task.pk).update(processing_node=node)
        res = self.client.patch(task_url, {'processing_node': node.id, 'name': 'renamed'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        # The identifier of the job on the node cannot be changed
        res = self.client.patch(task_url, {'uuid': 'changed'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.task.refresh_from_db()
        self.assertEqual(self.task.uuid, '')

        Task.objects.filter(pk=self.task.pk).update(processing_node=None)
        assign_perm('view_processingnode', self.user, node)
        res = self.client.patch(task_url, {'processing_node': node.id}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['processing_node'], node.id)

    def test_editing_project_keeps_owner(self):
        for perm in ('view_project', 'change_project'):
            assign_perm(perm, self.user, self.other_project)

        res = self.client.put("/api/projects/{}/".format(self.other_project.id), {'name': 'edited'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.other_project.refresh_from_db()
        self.assertEqual(self.other_project.name, 'edited')
        self.assertEqual(self.other_project.owner, self.other_user)

        res = self.client.post("/api/projects/", {'name': 'new'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Project.objects.get(pk=res.data['id']).owner, self.user)

    def test_system_presets_are_read_only(self):
        preset = Preset.objects.filter(system=True).first()
        url = "/api/presets/{}/".format(preset.id)
        for username in ["testuser", "testsuperuser"]:
            self.client.login(username=username, password="test1234")
            res = self.client.patch(url, {'name': 'changed'}, format='json')
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
            res = self.client.put(url, {'name': 'changed', 'options': []}, format='json')
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        res = self.client.delete("/api/presets/999999/")
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_chunk_uuid_cannot_escape_temp_dir(self):
        outside = os.path.join(settings.MEDIA_ROOT, 'outside')
        res = self.upload_chunk(0, 0, b'AAAA', uuid=outside)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(os.path.exists(outside + '.upload'))

        self.assertEqual(self.upload_chunk(0, 0, b'AAAA', uuid='../').status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.upload_chunk(0, -1, b'AAAA').status_code, status.HTTP_400_BAD_REQUEST)

    def test_chunk_retries(self):
        image_path = self.task.get_image_path('a.jpg')

        # Each chunk is received twice, including the first and the last
        for index, offset, data in [(0, 0, b'AAAA'), (1, 4, b'BBBB'), (2, 8, b'CC')]:
            for _ in range(2):
                res = self.upload_chunk(index, offset, data)
                self.assertEqual(res.status_code, status.HTTP_200_OK)

        self.assertEqual(res.data['uploaded'], {'a.jpg': 10})
        with open(image_path, 'rb') as f:
            self.assertEqual(f.read(), b'AAAABBBBCC')

        # A missing chunk is an error, not a corrupted image
        self.upload_chunk(0, 0, b'AAAA')
        self.assertEqual(self.upload_chunk(2, 8, b'DD').status_code, status.HTTP_400_BAD_REQUEST)

    def test_active_content_is_not_rendered(self):
        self.task.public = True
        self.task.save()
        os.makedirs(self.task.assets_path(), exist_ok=True)

        for filename, disposition in [('a.html', 'attachment'), ('a.svg', 'attachment'), ('a.xml', 'attachment'), ('a.png', 'inline')]:
            with open(self.task.assets_path(filename), 'w') as f:
                f.write('<script>alert(1)</script>')
            res = APIClient().get("/api/projects/{}/tasks/{}/assets/{}".format(self.project.id, self.task.id, filename))
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.assertTrue(res['Content-Disposition'].startswith(disposition))
            self.assertEqual(res['X-Content-Type-Options'], 'nosniff')

    def test_other_websites_cannot_use_session(self):
        res = self.client.get("/api/projects/", HTTP_ORIGIN="https://example.com")
        self.assertFalse(res.has_header('Access-Control-Allow-Credentials'))

        res = APIClient().post("/login/", {'username': 'testuser', 'password': 'test1234'})
        self.assertEqual(res.cookies['sessionid']['samesite'], 'Lax')

    def test_notification_settings(self):
        plugin = get_plugin_by_name('tasknotification', only_active=False)
        enable_plugin('tasknotification')
        plugin.get_global_data_store().set_string('smtp_password', 'secret-pass')
        url = "/plugins/tasknotification/"

        self.assertEqual(self.client.get(url).status_code, status.HTTP_403_FORBIDDEN)

        self.client.login(username="testsuperuser", password="test1234")
        res = self.client.get(url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertNotContains(res, 'secret-pass')

        # A blank password keeps the current one
        config = {'notification_app_name': 'x', 'smtp_to_address': 'a@example.com', 'smtp_from_address': 'a@example.com',
                  'smtp_server': 'mail.example.com', 'smtp_port': 25, 'smtp_username': 'u', 'smtp_password': '', 'apply_configuration': 'yes'}
        self.client.post(url, config)
        self.assertEqual(plugin.get_global_data_store().get_string('smtp_server'), 'mail.example.com')
        self.assertEqual(plugin.get_global_data_store().get_string('smtp_password'), 'secret-pass')

        self.client.post(url, dict(config, smtp_password='new-pass'))
        self.assertEqual(plugin.get_global_data_store().get_string('smtp_password'), 'new-pass')
