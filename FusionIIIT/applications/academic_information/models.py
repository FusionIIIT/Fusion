from django.db import models
from django.contrib.auth.models import User

from applications.globals.models import ExtraInfo, Faculty, Designation, DepartmentInfo

from applications.programme_curriculum.models import Batch

class Constants:
    HOLIDAY_TYPE = (
        ('restricted', 'restricted'),
        ('closed', 'closed'),
        ('vacation', 'vacation')
    )

    ATTEND_CHOICES = (
        ('present', 'present'),
        ('absent', 'absent')
    )

    BRANCH = (
        ('CSE','CSE'),
        ('ECE','ECE'),
        ('ME','ME'),
        ('DESIGN','DESIGN'),
        ('Common','Common'),
    )

    PROGRAMME = (
        ('B.Tech', 'B.Tech'),
        ('B.Des', 'B.Des'),
        ('M.Tech', 'M.Tech'),
        ('M.Des', 'M.Des'),
        ('PhD', 'PhD')
    )

    CATEGORY = (
        ('GEN', 'General'),
        ('SC', 'Scheduled Castes'),
        ('ST', 'Scheduled Tribes'),
        ('OBC', 'Other Backward Classes')
    )

    MTechSpecialization = (
        ('Power and Control', 'Power and Control'),
        ('Power & Control', 'Power & Control'),  # Alternative format
        ('Microwave and Communication Engineering', 'Microwave and Communication Engineering'),
        ('Communication and Signal Processing', 'Communication and Signal Processing'),
        ('Micro-nano Electronics', 'Micro-nano Electronics'),
        ('Nanoelectronics and VLSI Design', 'Nanoelectronics and VLSI Design'),
        ('CAD/CAM', 'CAD/CAM'),
        ('Design', 'Design'),
        ('Manufacturing', 'Manufacturing'),
        ('Manufacturing and Automation', 'Manufacturing and Automation'),
        ('CSE', 'CSE'),
        ('AI & ML', 'AI & ML'),
        ('Data Science', 'Data Science'),
        ('Mechatronics', 'Mechatronics'),
        ('MDes', 'MDes'),
        ('None', 'None'),
        ('', 'No Specialization')
    )

    COURSE_TYPE = (
        ('Professional Core', 'Professional Core'),
        ('Professional Elective', 'Professional Elective'),
        ('Professional Lab', 'Professional Lab'),
        ('Engineering Science', 'Engineering Science'),
        ('Natural Science', 'Natural Science'),
        ('Humanities', 'Humanities'),
        ('Design', 'Design'),
        ('Manufacturing', 'Manufacturing'),
        ('Management Science', 'Management Science'),
    )


def compute_section(discipline_name, roll_no, programme=None):
    """Return the section (A-F) for an undergraduate student, else None.

    Section is a pure function of (discipline, roll-number parity):
      - CSE  -> 'A' if the roll number is odd, else 'B'
      - ECE  -> 'C',  Mechanical -> 'D',  Design -> 'E',  Smart Manufacturing -> 'F'

    Sections apply only to undergraduate programmes (B.Tech / B.Des); when
    ``programme`` is given and is not one of those, returns None (an M.Tech
    "CSE" student must not get A/B). When ``programme`` is None the check is
    skipped (caller is assumed to have already scoped to UG students).

    Because it is fully derived, it must be (re)computed wherever a student's
    discipline is set or changed (onboarding, branch change). Accepts both the
    canonical Discipline name ("Computer Science and Engineering") and short
    acronyms ("CSE"). Returns None for unknown disciplines.
    """
    if not discipline_name:
        return None
    if programme is not None and str(programme).strip().upper() not in ('B.TECH', 'B.DES'):
        return None
    import re
    name = str(discipline_name).strip().lower()
    match = re.search(r'(\d+)\s*$', str(roll_no or ''))

    if 'computer science' in name or name == 'cse':
        if not match:
            return None
        return 'A' if int(match.group(1)) % 2 == 1 else 'B'
    if 'electronic' in name or name == 'ece':
        return 'C'
    if 'mechanical' in name or name in ('me', 'mech'):
        return 'D'
    if 'design' in name:
        return 'E'
    if 'smart manufacturing' in name or name in ('sm', 'smart'):
        return 'F'
    return None


def resolve_offering(student, course, year, semester_type):
    """Return the CourseInstructor (offering) a student belongs to for a course
    in a given term, or None if it cannot be determined unambiguously.

    Resolution order:
      1. Core: the offering whose section_label matches the student's section.
      2. Elective / single-offering: the offering with no section (NULL).
      3. If exactly one offering exists for the term, use it.
    ``year`` must be CourseInstructor.year: a registration's working_year for
    Odd and Even semesters, one less for Summer (see offering_year).
    """
    from applications.programme_curriculum.models import CourseInstructor
    return pick_offering(student, list(CourseInstructor.objects.filter(
        course_id=course, year=year, semester_type=semester_type,
    )))


def pick_offering(student, offerings):
    """Apply resolve_offering's rules to offerings already loaded for one course."""
    section = getattr(student, 'section', None)
    if section:
        for offering in offerings:
            if offering.section_label == section:
                return offering
    # Elective / single-offering: exactly one no-section offering. If more than
    # one exists (legacy team-taught rows), it is ambiguous -> return None rather
    # than guess an instructor, so it can be relabelled deliberately.
    nulls = [o for o in offerings if o.section_label is None]
    if len(nulls) == 1:
        return nulls[0]
    if not nulls and len(offerings) == 1:
        return offerings[0]
    return None


def offerings_by_course(course_ids, year, semester_type):
    """One query for many courses, grouped by course id, for pick_offering."""
    from applications.programme_curriculum.models import CourseInstructor
    grouped = {}
    offerings = CourseInstructor.objects.filter(
        course_id__in=course_ids, year=year, semester_type=semester_type,
    ).select_related('instructor_id__id__user')
    for offering in offerings:
        grouped.setdefault(offering.course_id_id, []).append(offering)
    return grouped


class Student(models.Model):
    '''
        Current Purpose : To store information pertinent to a user who is also a student
        
         

        ATTRIBUTES :

        id(globals.ExtraInfo) - one to one unique reference to the nominal details of the student[not nullable]
        program(char) - to store the programme (eg: Btech Mtech)
        batch(Integer) -  to store the batch year(eg 2019)
        batch_id(programme_curriculum.Batch) - reference to the Batch collective details(foreign key, can be null)
        cpi(Float) - to store the current CPI of the student
        category - to store the details about category of a sutdent (General/OBC etc)[not nullable]
        is_ews(bool) - whether the student holds EWS status, which category alone cannot express
        is_pwd(bool) - whether the student is a person with disability, orthogonal to category
        father_name(char) - father's name
        mother_name(char) - mother's name
        hall_no(integer) - the hostel number in which the student has been alloted a room
        room_no(char) - the room.no of the student
        specialization - to dentote the specialization for MTECH students[null is allowed]
        cur_sem_no(integer) - the current semester of the student

    '''
    id = models.OneToOneField(ExtraInfo, on_delete=models.CASCADE, primary_key=True)
    programme = models.CharField(max_length=10, choices=Constants.PROGRAMME)
    batch = models.IntegerField(default=2016)
    batch_id = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.CASCADE)
    cpi = models.FloatField(default=0)
    category = models.CharField(max_length=10, choices=Constants.CATEGORY, null=False)
    is_ews = models.BooleanField(default=False)
    is_pwd = models.BooleanField(default=False)
    father_name = models.CharField(max_length=70, default='',null=True)
    mother_name = models.CharField(max_length=70, default='',null=True)
    hall_no = models.IntegerField(default=0)
    room_no = models.CharField(max_length=10, blank=True, null=True)
    specialization = models.CharField(max_length=40,choices=Constants.MTechSpecialization, null=True, default='')
    curr_semester_no = models.IntegerField(default=1)
    # B.Tech section (A-F). Derived from discipline + roll parity via
    # compute_section(); (re)set at onboarding and on branch change. Null for
    # non-B.Tech students and disciplines without a section mapping.
    # Sections are whatever the office creates -- letters, digits or both --
    # so the value is not constrained to a fixed list.
    section = models.CharField(max_length=8, null=True, blank=True)

    def __str__(self):
        username = str(self.id.user.username)
        return username
        


class StudentStatusHistory(models.Model):
    """Each withdrawal and re-admission of a student: who, when, why.

    Written for a student who is (about to be) locked, so it is exempt from
    the student lock (see student_lock.py)."""
    ACTIONS = (('withdraw', 'Withdrawn'), ('readmit', 'Re-admitted'))

    student = models.ForeignKey(Student, on_delete=models.CASCADE,
                                related_name='status_history')
    action = models.CharField(max_length=16, choices=ACTIONS)
    previous_status = models.CharField(max_length=50)
    new_status = models.CharField(max_length=50)
    reason = models.TextField()
    # The student's current semester (curr_semester_no) when the change was made.
    semester_no = models.IntegerField(null=True, blank=True)
    performed_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL,
                                     related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', '-id')

    def __str__(self):
        return f'{self.student_id} {self.action}'


class SemesterDrop(models.Model):
    """A semester the student dropped: for it they take part in nothing
    (semester_drop.py). Live until cancelled; a cancelled drop is kept with
    who cancelled it, when and why."""
    student = models.ForeignKey(Student, on_delete=models.CASCADE,
                                related_name='semester_drops')
    semester_no = models.PositiveIntegerField()
    academic_year = models.CharField(max_length=9)
    reason = models.TextField()
    recorded_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL,
                                    related_name='+')
    recorded_at = models.DateTimeField(auto_now_add=True)
    cancelled_by = models.ForeignKey(User, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name='+')
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.TextField(blank=True, default='')

    class Meta:
        ordering = ('semester_no', '-recorded_at', '-id')
        constraints = [
            models.UniqueConstraint(
                fields=('student', 'semester_no'),
                condition=models.Q(cancelled_at__isnull=True),
                name='one_live_drop_per_semester'),
        ]

    def __str__(self):
        return f'{self.student_id} drops semester {self.semester_no}'


class Course(models.Model):
   
    course_name = models.CharField(max_length=600)
    course_details = models.TextField(max_length=500)

    class Meta:
        db_table = 'Course'

    def __str__(self):
        return self.course_name


class Curriculum(models.Model):
   
    curriculum_id = models.AutoField(primary_key=True)
    course_code = models.CharField(max_length = 20)
    course_id = models.ForeignKey(Course,on_delete= models.CASCADE)
    credits = models.IntegerField()
    course_type = models.CharField(choices=Constants.COURSE_TYPE, max_length=25)
    programme = models.CharField(choices=Constants.PROGRAMME, max_length=10)
    branch = models.CharField(choices=Constants.BRANCH, max_length=10, default='Common')
    batch = models.IntegerField()
    sem = models.IntegerField()
    optional = models.BooleanField(default=False)
    floated = models.BooleanField(default=False)

    class Meta:
        db_table = 'Curriculum'
        unique_together = ('course_code', 'batch', 'programme')

    def __str__(self):
        return '{} - {}'.format(self.course_code,self.course_id.course_name)


class Curriculum_Instructor(models.Model):
    
    curriculum_id = models.ForeignKey(Curriculum, on_delete=models.CASCADE)
    instructor_id = models.ForeignKey(ExtraInfo, on_delete=models.CASCADE)
    chief_inst = models.BooleanField(default=False)

    class Meta:
        db_table = 'Curriculum_Instructor'
        unique_together = ('curriculum_id', 'instructor_id')

    def __self__(self):
        return '{} - {}'.format(self.curriculum_id, self.instructor_id)
    
    def __str__(self):
        return '{} - {}'.format(self.curriculum_id.course_code,self.instructor_id.user.username)


class Student_attendance(models.Model):
   
    student_id = models.ForeignKey(Student,on_delete=models.CASCADE)

    instructor_id = models.ForeignKey(Curriculum_Instructor, on_delete=models.CASCADE)

    date = models.DateField()
    present = models.BooleanField(default=False)

    class Meta:
        db_table = 'Student_attendance'

    def __self__(self):
        return self.course_id


class Meeting(models.Model):
   
    venue = models.CharField(max_length=50)
    date = models.DateField()
    time = models.CharField(max_length=20)
    agenda = models.TextField()
    minutes_file = models.CharField(max_length=40)

    class Meta:
        db_table = 'Meeting'

    def __str__(self):
        return self.date


class Calendar(models.Model):

    AUDIENCE_CHOICES = (
        ('all', 'Everyone'),
        ('role', 'Specific Role'),
        ('programme', 'Specific Programme Level'),
        ('batch', 'Specific Batch'),
        ('department', 'Specific Department'),
        ('individual', 'Specific Individuals'),
    )

    from_date = models.DateField()
    to_date = models.DateField()
    from_time = models.TimeField(null=True, blank=True)
    to_time = models.TimeField(null=True, blank=True)
    description = models.CharField(max_length=40)
    audience_type = models.CharField(max_length=20, choices=AUDIENCE_CHOICES, default='all')
    target_role = models.ForeignKey(Designation, null=True, blank=True, on_delete=models.SET_NULL)
    target_department = models.ForeignKey(DepartmentInfo, null=True, blank=True, on_delete=models.SET_NULL)
    target_batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.SET_NULL)
    target_users = models.ManyToManyField(User, blank=True, related_name='targeted_calendar_events')
    # Who it is for, see globals/audience.py. The target_* fields above hold the
    # single target of events made before this one.
    targets = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = 'Calendar'

    def __str__(self):
        return self.description


class Holiday(models.Model):
   
    holiday_date = models.DateField()
    holiday_name = models.CharField(max_length=40)
    holiday_type = models.CharField(default='restricted', max_length=30,
                                    choices=Constants.HOLIDAY_TYPE)

    class Meta:
        db_table = 'Holiday'

    def __str__(self):
        return self.holiday_name


class Grades(models.Model):
    
    student_id = models.ForeignKey(Student,on_delete=models.CASCADE)
    curriculum_id = models.ForeignKey(Curriculum,on_delete=models.CASCADE)
    grade = models.CharField(max_length=4)
    verify =models.BooleanField(default=False)

    class Meta:
        db_table = 'Grades'


class Spi(models.Model):
    
    sem = models.IntegerField()
    student_id = models.ForeignKey(Student, on_delete=models.CASCADE)
    spi = models.FloatField(default=0)

    class Meta:
        db_table = 'Spi'
        unique_together = ('student_id', 'sem')

    def __self__(self):
        return self.sem


class Timetable(models.Model):
    
    upload_date = models.DateTimeField(auto_now_add=True)
    time_table = models.FileField(upload_to='Administrator/academic_information/')
    batch = models.IntegerField(default="2016")
    programme = models.CharField(max_length=10, choices=Constants.PROGRAMME)
    branch = models.CharField(max_length=10, choices=Constants.BRANCH, default="Common")
    class Meta:
        db_table = 'Timetable'


class Exam_timetable(models.Model):
   
    upload_date = models.DateField(auto_now_add=True)
    exam_time_table = models.FileField(upload_to='Administrator/academic_information/')
    batch = models.IntegerField(default="2016")
    programme = models.CharField(max_length=10, choices=Constants.PROGRAMME)

    class Meta:
        db_table = 'Exam_Timetable'
