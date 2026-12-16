"""PF No. (the institute's employee number) is kept on the profile, shown on
GET /api/profile/, and cannot be changed by the person through the profile
edit. Sysadmin's employee import writes it."""
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from applications.academic_information.status_test_utils import make_staff, token_for
from applications.globals.models import ExtraInfo


class PfNumberTests(TestCase):
    def client_for(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token ' + token_for(user))
        return client

    def test_profile_shows_pf_number(self):
        user = make_staff('clerk1', designation='Junior Assistant')
        ExtraInfo.objects.filter(user=user).update(pf_no='1018')
        response = self.client_for(user).get('/api/profile/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['profile']['pf_no'], '1018')

    def test_pf_number_is_empty_by_default(self):
        user = make_staff('clerk2', designation='Junior Assistant')
        self.assertIsNone(ExtraInfo.objects.get(user=user).pf_no)

    def test_two_people_cannot_share_a_pf_number(self):
        first = make_staff('clerk3', designation='Junior Assistant')
        second = make_staff('clerk4', designation='Junior Assistant')
        ExtraInfo.objects.filter(user=first).update(pf_no='77')
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExtraInfo.objects.filter(user=second).update(pf_no='77')

    def test_person_cannot_edit_own_pf_number(self):
        user = make_staff('clerk5', designation='Junior Assistant')
        response = self.client_for(user).put('/api/profile_update/', {'profilesubmit': {'pf_no': '1'}},
                                             format='json')
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIsNone(ExtraInfo.objects.get(user=user).pf_no)
