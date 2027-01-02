import os
import tempfile

from django.contrib.auth.models import User
from django.test import Client
from unittest import mock

from app.models import Project, Task

from .classes import BootTestCase


class TestOperationsPage(BootTestCase):
    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.get(username='testsuperuser')
        self.regular_user = User.objects.get(username='testuser')
        self.project = Project.objects.create(owner=self.admin_user, name='Ops Project')

    def test_staff_can_view_operations_page(self):
        self.client.login(username='testsuperuser', password='test1234')

        response = self.client.get('/operations/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Platform Audit')
        self.assertContains(response, 'OneDrive Folder Intake')
        self.assertContains(response, 'Operations dashboard')

    def test_regular_user_cannot_view_operations_page(self):
        self.client.login(username='testuser', password='test1234')

        response = self.client.get('/operations/')

        self.assertEqual(response.status_code, 302)

    def test_staff_can_dry_run_onedrive_intake_from_ui(self):
        self.client.login(username='testsuperuser', password='test1234')
        with tempfile.TemporaryDirectory() as temp_dir:
            dataset_dir = os.path.join(temp_dir, 'capture-a')
            os.makedirs(dataset_dir)
            for index in range(2):
                with open(os.path.join(dataset_dir, 'image-{}.jpg'.format(index)), 'wb') as image:
                    image.write(b'image')

            response = self.client.post(
                '/operations/',
                {
                    'project': self.project.id,
                    'folder': temp_dir,
                    'min_age': '0',
                    'dry_run': 'on',
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'capture-a')
        self.assertContains(response, 'ready')
        self.assertEqual(Task.objects.filter(project=self.project).count(), 0)

    def test_staff_can_run_checks_from_ui(self):
        self.client.login(username='testsuperuser', password='test1234')

        response = self.client.get('/operations/')
        self.assertIsNone(response.context['check_result'])

        for check, name in (('security', 'Security review'), ('production', 'Production readiness')):
            response = self.client.get('/operations/', {'check': check})
            self.assertEqual(response.status_code, 200)
            result = response.context['check_result']
            self.assertEqual(str(result['label']), name)
            self.assertGreater(len(result['results']), 0)
            statuses = [item.status for item in result['results']]
            self.assertEqual(statuses, sorted(statuses, key=['error', 'warning', 'ok'].index))

        # HTTP is only a warning on a trusted network
        with mock.patch('app.views.app.run_security_review') as run_check, \
                mock.patch.dict('app.views.app.OPERATIONS_CHECKS', {'security': ('Security review', run_check)}):
            run_check.return_value = mock.Mock(counts={}, results=[])
            self.client.get('/operations/', {'check': 'security', 'allow_http': '1'})
            run_check.assert_called_once_with(allow_http=True)

        # Unknown checks are ignored
        response = self.client.get('/operations/', {'check': 'other'})
        self.assertIsNone(response.context['check_result'])

    def test_staff_can_create_demo_projects_from_ui(self):
        self.client.login(username='testsuperuser', password='test1234')

        for _ in range(2):
            response = self.client.post('/operations/', {'action': 'create_demo_projects'})
            self.assertRedirects(response, '/operations/')
            self.assertEqual(Project.objects.filter(owner=self.admin_user, name__startswith='Demo - ').count(), 3)

        self.client.login(username='testuser', password='test1234')
        self.client.post('/operations/', {'action': 'create_demo_projects'})
        self.assertFalse(Project.objects.filter(owner=self.regular_user, name__startswith='Demo - ').exists())
