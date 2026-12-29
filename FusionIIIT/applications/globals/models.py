import datetime

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class Constants:
    # Class for various choices on the enumerations
    SEX_CHOICES = (
        ('M', 'Male'),
        ('F', 'Female'),
        ('O', 'Other')
    )

    USER_CHOICES = (
        ('student', 'student'),
        ('staff', 'staff'),
        ('compounder', 'compounder'),
        ('faculty', 'faculty')
    )

    RATING_CHOICES = (
        (1, 1),
        (2, 2),
        (3, 3),
        (4, 4),
        (5, 5),
    )

    MODULES = (
        ("academic_information", "Academic"),
        ("central_mess", "Central Mess"),
        ("complaint_system", "Complaint System"),
        ("eis", "Employee Imformation System"),
        ("file_tracking", "File Tracking System"),
        ("health_center", "Health Center"),
        ("leave", "Leave"),
        ("online_cms", "Online Course Management System"),
        ("placement_cell", "Placement Cell"),
        ("scholarships", "Scholarships"),
        ("visitor_hostel", "Visitor Hostel"),
        ("other", "Other"),
    )

    ISSUE_TYPES = (
        ("feature_request", "Feature Request"),
        ("bug_report", "Bug Report"),
        ("security_issue", "Security Issue"),
        ("ui_issue", "User Interface Issue"),
        ("other", "Other than the ones listed"),
    )

    TITLE_CHOICES = (
        ("Mr.", "Mr."),
        ("Mrs.", "Mrs."),
        ("Ms.", "Ms."),
        ("Dr.", "Dr."),
        ("Professor", "Prof."),
        ("Shreemati", "Shreemati"),
        ("Shree", "Shree")
    )

    DESIGNATIONS = (
        ('academic', 'Academic Designation'),
        ('administrative', 'Administrative Designation'),
    )
    # ALUMNI, ARCHIVED and LEFT are written by the System Administrator;
    # WITHDRAWN by the academic office. All four lock the student (see
    # academic_information.student_status).
    USER_STATUS = (
        ("NEW", "NEW"),
        ("PRESENT", "PRESENT"),
        ("ALUMNI", "ALUMNI"),
        ("WITHDRAWN", "WITHDRAWN"),
        ("ARCHIVED", "ARCHIVED"),
        ("LEFT", "LEFT"),
    )


class Designation(models.Model):
    '''
        Current Purpose : To store and segregate information regarding a designation in a the department  
        Eg : rewacaretaker -- Administrative designation

        ATTRIBUTES :

        name(char) - to store the designation name as information eg: dean_rspc
        full_name(char) - to store the full name of the designation eg: Dean(Research, Sponsered Projects and Consultancy)
        type(char) - to store the designation type eg: Academic designation
    '''
    name = models.CharField(max_length=50, unique=True,
                            blank=False, default='student')
    full_name = models.CharField(
        max_length=100, default='Computer Science and Engineering')

    type = models.CharField(
        max_length=30, default='academic', choices=Constants.DESIGNATIONS)

    def __str__(self):
        return self.name


class DepartmentInfo(models.Model):
    '''
        Current Purpose : To store the list of departments in the institute 
        Eg : CSE, ME, Finance etct
        ! - Disciplines(CSE,ECE,etc) and Departments(Finance,etc) are under the same table.
        ! - Can incorporate more attributes

        ATTRIBUTES :

        name(char) - to store the department name as information
    '''

    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return 'department: {}'.format(self.name)


class ExtraInfo(models.Model):
    '''
        Current Purpose : to store one to one mapping of information for each user under django.contrib.auth.User

        

        ATTRIBUTES :

        id(char) - primary key defined for augmenting extra information (is redundant)
        user(User) - one to one field for linking the extra information to the User
        title(char) - to store title of the personeg : Mr, Ms, Dr)
        sex(char) - to store the gender from SEX_CHOICES
        date_of_birth(DateTime) - Date of birth of user
        user_status(char) - Defines whether the user is new or is already part of the Institute
        address(char) - address of the user
        phone_no(BigInt) - the phone number of the user
        user_type(char) - type of user (eg : student, staff)
        department(DepartmentInfo) - to link a user to a department from DepartmentInfo table
        profile_picture(ImageField) - profile photo of the user
        about_me(text) - to store extra information of the user

    '''
    id = models.CharField(max_length=20, primary_key=True)
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    title = models.CharField(
        max_length=20, choices=Constants.TITLE_CHOICES, default='Dr.')
    sex = models.CharField(
        max_length=2, choices=Constants.SEX_CHOICES, default='M')
    date_of_birth = models.DateField(default=datetime.date(1970, 1, 1))
    user_status = models.CharField(
        max_length=50, choices=Constants.USER_STATUS, default='PRESENT')
    address = models.TextField(max_length=1000, default="")
    phone_no = models.BigIntegerField(null=True, default=9999999999)
    user_type = models.CharField(max_length=20, choices=Constants.USER_CHOICES)
    department = models.ForeignKey(
        DepartmentInfo, on_delete=models.CASCADE, null=True, blank=True)
    profile_picture = models.ImageField(
        null=True, blank=True, upload_to='globals/profile_pictures')
    about_me = models.TextField(default='NA', max_length=1000, blank=True)
    date_modified = models.DateTimeField('date_updated', blank=True, null=True)
    last_selected_role = models.CharField(max_length=20, null=True, blank=True)
    # Institute PF number (employee number) of faculty and staff; set by
    # sysadmin's employee import. Not the same as the username.
    pf_no = models.CharField(max_length=20, null=True, blank=True, unique=True)

    @property
    def age(self):
        timedelta = timezone.now().date() - self.date_of_birth
        return int(timedelta.days / 365)

    def __str__(self):
        return '{} - {}'.format(self.id, self.user.username)


class HoldsDesignation(models.Model):
    """
    Purpose : Records designations held by users.

    ATTRIBUTES :
    'user' refers to the permanent/tenured holder of the designation.
    'working' always refers to the user who's holding the title, either permanently or temporarily
    Use 'working' to handle permissions in code

    'designation(Designation)' - maps the designation to the user 
    held_at(DateTime) - stores the time at which the position was held
    """
    user = models.ForeignKey(
        User, related_name='holds_designations', on_delete=models.CASCADE)
    working = models.ForeignKey(
        User, related_name='current_designation', on_delete=models.CASCADE)
    designation = models.ForeignKey(
        Designation, related_name='designees', on_delete=models.CASCADE)
    held_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [['user', 'designation'], ['working', 'designation']]

    def __str__(self):
        return '{} - {}'.format(self.user.username, self.designation)


# TODO : ADD additional staff related fields when needed
class Staff(models.Model):
    '''
        Current Purpose : To store attributes relevant to a staff member 
        
        ! - Not complete yet

        ATTRIBUTES :

        id(ExtraInfo) - to establish attributes to a user
    '''
    id = models.OneToOneField(
        ExtraInfo, on_delete=models.CASCADE, primary_key=True)

    def __str__(self):
        return str(self.id)


# TODO : ADD additional employee related fields when needed
class Faculty(models.Model):
    '''
        Current Purpose : To store attributes relevant to a faculty 
        
        ! - Not complete yet

        ATTRIBUTES :

        id(ExtraInfo) - to establish attributes to a user
    '''
    id = models.OneToOneField(
        ExtraInfo, on_delete=models.CASCADE, primary_key=True)

        

    def __str__(self):
        # return str(self.id)
        return f"{self.id} - {self.id.user.first_name} {self.id.user.last_name}"


""" Feedback and bug report models start"""


class Feedback(models.Model):
    '''
        Current Purpose : To store the feedback of a user 
        
        

        ATTRIBUTES :

        user(User) - the 1-1 attribute for the user who has given a feedback
        rating - the rating given by the user
        feedback(Text) - the descriptive feedback given by the user
        timestamp(DateTime) - to store when the feedback was registered
    '''


    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="fusion_feedback")
    rating = models.IntegerField(choices=Constants.RATING_CHOICES)
    feedback = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.user.username + ": " + str(self.rating)


def Issue_image_directory(instance, filename):
    return 'issues/{0}/images/{1}'.format(instance.user.username, filename)


class IssueImage(models.Model):
    '''
        Current Purpose : To store images of an issue by a user 
        
        

        ATTRIBUTES :

        user(User) - to link the user who will upload the image
        image(Image) - the image of the issue
    '''
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    image = models.ImageField(upload_to=Issue_image_directory)


class Issue(models.Model):

    '''
        Current Purpose : To link an issue with issue images by a user and relevant details of the issue
        
        

        ATTRIBUTES :

        user(User) - to link the user who is reporting the issue
       report_type(char) - to store the issue type (eg: feature request, bug report etc ) 
       module(char) -  to store in which module the issue was found(eg : Academic, Mess etc)
       closed(boolean) -  to denote whether the issue has been resolved or not
       text(Text) -  textual description of the issue
       title(char) -  to store the title of the issue
       images(IssueImage) - reference to the images for the issue
       support(User) - manyTomany field to store the users who also support the issue
       timestamp(DateTime) - to keep track when the issue was first created
       added_on(DateTime) - to keep track of when the issue was last modified

    '''
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="reported_issues")
    report_type = models.CharField(
        max_length=63, choices=Constants.ISSUE_TYPES)
    module = models.CharField(max_length=63, choices=Constants.MODULES)
    closed = models.BooleanField(default=False)
    text = models.TextField()
    title = models.CharField(max_length=255)
    images = models.ManyToManyField(IssueImage, blank=True)
    support = models.ManyToManyField(User, blank=True)
    timestamp = models.DateTimeField(auto_now=True)
    added_on = models.DateTimeField(auto_now_add=True)


""" End of feedback and bug report models"""



class ModuleAccess(models.Model):
    designation = models.CharField(max_length=155)
    program_and_curriculum = models.BooleanField(default=False)
    course_registration = models.BooleanField(default=False)
    thesis_research = models.BooleanField(default=False)
    course_management = models.BooleanField(default=False)
    other_academics = models.BooleanField(default=False)
    spacs = models.BooleanField(default=False)
    department = models.BooleanField(default=False)
    database = models.BooleanField(default=False)
    examinations = models.BooleanField(default=False)
    hr = models.BooleanField(default=False)
    iwd = models.BooleanField(default=False)
    complaint_management = models.BooleanField(default=False)
    fts = models.BooleanField(default=False)
    purchase_and_store = models.BooleanField(default=False)
    rspc = models.BooleanField(default=False)
    hostel_management = models.BooleanField(default=False)
    mess_management = models.BooleanField(default=False)
    gymkhana = models.BooleanField(default=False)
    placement_cell = models.BooleanField(default=False)
    visitor_hostel = models.BooleanField(default=False)
    phc = models.BooleanField(default=False)

    def __str__(self):
        return self.designation
       

class PasswordResetTracker(models.Model):
    email = models.EmailField(unique=True)
    last_reset = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.email


class PasswordResetOTP(models.Model):
    """
    Stores a single active OTP record per username.
    - otp_hash         : HMAC-SHA256(SECRET_KEY, otp) — never stores plaintext OTP
    - attempts         : failed verify attempts; locked after OTP_MAX_ATTEMPTS
    - send_count       : OTPs sent in the current rate-limit window
    - window_start     : start of the current hour-long rate-limit window
    - expires_at       : OTP validity deadline (OTP_TTL_MINUTES from creation)
    - reset_token_hash : SHA-256 of the single-use reset token (set after OTP verified)
    - token_expires_at : reset token validity deadline (TOKEN_TTL_MINUTES from issue)
    - token_used       : True once the reset token has been consumed
    """
    OTP_TTL_MINUTES    = 10
    TOKEN_TTL_MINUTES  = 15
    OTP_MAX_ATTEMPTS   = 5
    OTP_HOURLY_LIMIT   = 3

    username           = models.CharField(max_length=150, db_index=True)
    otp_hash           = models.CharField(max_length=64)
    attempts           = models.PositiveSmallIntegerField(default=0)
    send_count         = models.PositiveSmallIntegerField(default=1)
    window_start       = models.DateTimeField()
    created_at         = models.DateTimeField(auto_now_add=True)
    expires_at         = models.DateTimeField()
    reset_token_hash   = models.CharField(max_length=64, null=True, blank=True)
    token_expires_at   = models.DateTimeField(null=True, blank=True)
    token_used         = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["username"], name="unique_active_otp_per_user")
        ]

    def __str__(self):
        return f"OTP record for {self.username}"


class Announcement(models.Model):
    """
    Current Purpose : An acadadmin-composed announcement targeted at a specific
    audience. On creation, recipients are resolved and fanned out via the
    existing django-notifications-hq notify.send(..., flag="announcement")
    pipeline, so delivery/read-state reuses the Notification model as-is.
    """
    AUDIENCE_CHOICES = (
        ('all', 'Everyone'),
        ('role', 'Specific Role'),
        ('programme', 'Specific Programme Level'),
        ('batch', 'Specific Batch'),
        ('department', 'Specific Department'),
        ('individual', 'Specific Individuals'),
    )

    PROGRAMME_CHOICES = (
        ('UG', 'Undergraduate'),
        ('PG', 'Postgraduate'),
        ('PHD', 'Doctoral'),
    )

    created_by = models.ForeignKey(
        ExtraInfo, null=True, blank=True, on_delete=models.SET_NULL, related_name='announcements_created')
    title = models.CharField(max_length=200)
    message = models.TextField()
    audience_type = models.CharField(max_length=20, choices=AUDIENCE_CHOICES)
    target_role = models.ForeignKey(
        Designation, null=True, blank=True, on_delete=models.SET_NULL)
    target_programme = models.CharField(
        max_length=3, choices=PROGRAMME_CHOICES, null=True, blank=True)
    target_department = models.ForeignKey(
        DepartmentInfo, null=True, blank=True, on_delete=models.SET_NULL)
    target_batch = models.ForeignKey(
        'programme_curriculum.Batch', null=True, blank=True, on_delete=models.SET_NULL)
    target_users = models.ManyToManyField(
        User, blank=True, related_name='targeted_announcements')
    # Who it is for, see audience.py. The target_* fields above hold the single
    # target of announcements made before this one.
    targets = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


# Student profile records (moved from placement_cell); see models_profile.py.
from .models_profile import (  # noqa: E402,F401
    Achievement, Course, Education, Experience, Has, Patent, Project,
    Publication, Skill, StudentBankDetails,
)
