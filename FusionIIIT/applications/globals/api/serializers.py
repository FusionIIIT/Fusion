from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from rest_framework import serializers

from notifications.models import Notification

from applications.globals.audience import clean_targets
from applications.globals.models import (ExtraInfo, HoldsDesignation, DepartmentInfo,
                                        Designation, Announcement)

from applications.globals.api.serializers_profile import (SkillSerializer, HasSerializer,
                                                         EducationSerializer, CourseSerializer, ExperienceSerializer,
                                                         ProjectSerializer, AchievementSerializer, PublicationSerializer,
                                                         PatentSerializer, StudentBankDetailsSerializer)

User = get_user_model()

class UserLoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=30, required=True)
    password = serializers.CharField(required=True, write_only=True)


class AuthUserSerializer(serializers.ModelSerializer):
    auth_token = serializers.SerializerMethodField()

    class Meta:
         model = User
         fields = ('auth_token',)

    def get_auth_token(self, obj):
        Token.objects.filter(user=obj).delete()
        token = Token.objects.create(user=obj)
        return token.key

class NotificationSerializer(serializers.ModelSerializer):
    data = serializers.SerializerMethodField()

    class Meta:
        model=Notification
        fields=('__all__')

    def get_data(self, obj):
        import json, ast
        payload = obj.data
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except Exception:
                try:
                    payload = ast.literal_eval(payload)
                except Exception:
                    payload = {}
        return json.dumps(payload if isinstance(payload, dict) else {})

class DepartmentInfoSerializer(serializers.ModelSerializer):

    class Meta:
        model = DepartmentInfo
        fields = ('__all__')

class ExtraInfoSerializer(serializers.ModelSerializer):
    department = DepartmentInfoSerializer()
    class Meta:
        model = ExtraInfo
        fields = ('department','id','title','sex','date_of_birth',
                'address','phone_no','user_type','user_status','about_me','pf_no')
        read_only_fields = ('pf_no',)

class UserSerializer(serializers.ModelSerializer):

    class Meta:
        model = User
        exclude = ('password',)

class DesignationSerializer(serializers.ModelSerializer):

    class Meta:
        model = Designation
        fields = ('__all__')

class HoldsDesignationSerializer(serializers.ModelSerializer):
    user = UserSerializer()
    designation = DesignationSerializer()

    class Meta:
        model = HoldsDesignation
        fields = ('user','designation','held_at')

class AnnouncementSerializer(serializers.ModelSerializer):

    class Meta:
        model = Announcement
        fields = ('id', 'title', 'message', 'audience_type', 'targets', 'created_at')

    def validate(self, attrs):
        try:
            attrs['targets'] = clean_targets(attrs['audience_type'], attrs.get('targets'))
        except ValueError as error:
            raise serializers.ValidationError({'targets': str(error)})
        return attrs
