"""A role taken away in System Admin must not stay the one its holder acts in."""
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from applications.globals.models import (
    Designation, ExtraInfo, HoldsDesignation, ModuleAccess,
)


class RemovedRoleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='prof')
        ExtraInfo.objects.create(id='prof', user=self.user, user_type='faculty')
        self.hold('Assistant Professor')
        ModuleAccess.objects.create(designation='Assistant Professor', examinations=True)
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION='Token ' + Token.objects.create(user=self.user).key)

    def hold(self, name):
        designation, _ = Designation.objects.get_or_create(name=name)
        HoldsDesignation.objects.create(
            user=self.user, working=self.user, designation=designation)

    def last_role(self, role):
        ExtraInfo.objects.filter(user=self.user).update(last_selected_role=role)

    def me(self):
        response = self.client.get('/api/auth/me')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['last_selected_role']

    def stored(self):
        return ExtraInfo.objects.get(user=self.user).last_selected_role

    def test_a_removed_role_falls_back_to_the_base_role(self):
        self.last_role('acadadmin')
        self.assertEqual(self.me(), 'Assistant Professor')
        self.assertEqual(self.stored(), 'Assistant Professor')

    def test_the_base_role_comes_before_other_offices(self):
        self.hold('Aaa Office')
        self.last_role('acadadmin')
        self.assertEqual(self.me(), 'Assistant Professor')

    def test_a_role_still_held_is_kept(self):
        self.hold('acadadmin')
        self.last_role('acadadmin')
        self.assertEqual(self.me(), 'acadadmin')
        self.assertEqual(self.stored(), 'acadadmin')

    def test_never_having_chosen_is_left_alone(self):
        self.assertIsNone(self.me())
        self.assertIsNone(self.stored())

    def test_no_role_left_clears_the_choice(self):
        HoldsDesignation.objects.filter(working=self.user).delete()
        self.last_role('acadadmin')
        self.assertIsNone(self.me())
        self.assertIsNone(self.stored())

    def test_a_name_too_long_to_store_is_still_answered(self):
        HoldsDesignation.objects.filter(working=self.user).delete()
        self.hold('Junior Engineer (Electrical)')
        self.last_role('acadadmin')
        self.assertEqual(self.me(), 'Junior Engineer (Electrical)')
        self.assertIsNone(self.stored())
